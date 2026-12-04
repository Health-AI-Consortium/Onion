"""Full chain: v6 central → v6 local + bridge org → Flare server → Flare clients.

    user task ──> examples.mnist.central (top layer, mocked v6)
                    ├─ org 0: examples.mnist.local                  (regular v6 node)
                    └─ org 1: bridge node (onion.v6.entrypoint) ──> OnionController (Flare server)
                                                             ├─ site-1: OnionExecutor → examples.mnist.local
                                                             └─ site-2: OnionExecutor → examples.mnist.local

The top layer is mocked v6 (``MockClient``). For its bridge org, the real entrypoint
runs as a subprocess, set up like a vantage6 bridge node (``onion.v6.mock.node_bridge``):
it runs the generic Flare job with the nvflare venv (``ONION_NVFLARE_PYTHON``) in the
Flare simulator (``ONION_FLARE_ENV=sim``). The Flare side is fully generic:
nothing in it is specific to the MNIST example. Passthrough mode: the central sees one result per
Flare site, so it averages over 3 "clients". Every top-level round starts one Flare
job. Each site (and org 0) trains on its own MNIST partition.

Reduce mode (``examples.mnist_reduce``, whose ``local`` is ``@onion.reducible``): the
Flare network runs 2 sub-rounds of FedAvg on its own server and returns one model, so
the central sees 2 "clients": org 0 and the whole Flare network.

Sub-central mode (``examples.mnist_sub_central``, whose ``local`` is
``@onion.sub_central(central)``): the bridge node runs the example's own ``central``
(2 rounds of FedAvg over the Flare sites, both in one Flare job) and returns one model;
again 2 "clients" for the top-level central.

Run from the repo root: python -m test.test_mnist_v6_central_flare
(add --docker to have the Flare sites run the unmodified v6 image ``onion-mnist:dev``
with ``docker run``, as in production; builds the image first)
(add --fast to only run the in-process fake bridge: a few seconds, no Flare and no
MNIST partitions needed)
"""
import json
import os
import sys
import tempfile
from pathlib import Path

from examples.mnist import local
from onion.protocol import Envelope, Mode, wrap_results
from onion.reduce import run_sub_rounds
from onion.v6.mock import MockClient, mock_datasets, node_bridge, run_as_node
from onion.v6.sub_central import run_sub_central

ROOT = Path(__file__).resolve().parents[1]
PARTITIONS = ROOT / "test" / "test_data" / "MNIST" / "partitions"
NVFLARE_PYTHON = Path(os.environ.get("ONION_NVFLARE_ENV", ROOT / ".venv-nvf")) / "bin" / "python"
N_FLARE_SITES = 2
REGULAR_ORG, BRIDGE_ORG = 0, 1
MAX_SAMPLES = 1000


def run_central(bridge, num_rounds: int, package: str = "examples.mnist") -> dict:
    config = {
        "num_rounds": num_rounds,
        "participating_orgs": [REGULAR_ORG, BRIDGE_ORG],
        "seed": 7,
        "max_samples": MAX_SAMPLES,  # keep it quick
        "sub_rounds": 1,  # Flare rounds per top-level round
    }
    client = MockClient(mock_datasets(2), package, bridges={BRIDGE_ORG: bridge})
    task = client.task.create(input_={"method": "central", "kwargs": {"config": config}},
                              organizations=[REGULAR_ORG])
    (result,) = client.wait_for_results(task.get("id"))
    assert set(result) == {"model_weights", "sample_size", "metrics"}, result.keys()
    assert len(result["metrics"]) == num_rounds, result["metrics"].keys()
    return result


def test_fake_passthrough_bridge():
    """Bridge returning one result per lower site (passthrough): central must see 1 + 2 results."""
    calls = []

    def bridge(envelope: Envelope):
        calls.append(envelope)
        results = [local(*envelope.args, **envelope.kwargs) for _ in range(N_FLARE_SITES)]
        return wrap_results(results, sites=[f"site-{i + 1}" for i in range(N_FLARE_SITES)])

    result = run_central(bridge, num_rounds=2)
    assert len(calls) == 2 and all(e.method == "local" and e.package == "examples.mnist" for e in calls)
    assert result["sample_size"] == (1 + N_FLARE_SITES) * MAX_SAMPLES, result["sample_size"]
    assert len(result["metrics"]["round 1"]) == 1 + N_FLARE_SITES, result["metrics"]["round 1"]
    print("fake passthrough bridge: ok", flush=True)


def test_fake_reduce_bridge():
    """Bridge that reduces in-process (same sub-round loop as the Flare server): central sees 2 results."""
    sites = [f"site-{i + 1}" for i in range(N_FLARE_SITES)]
    calls = []

    def bridge(envelope: Envelope):
        calls.append(envelope)
        reduced, _ = run_sub_rounds(envelope, lambda call, _: (
            [local(*call.args, **call.kwargs) for _ in sites], sites))
        return reduced

    result = run_central(bridge, num_rounds=2, package="examples.mnist_reduce")
    assert len(calls) == 2 and all(e.mode is Mode.REDUCE and e.sub_rounds == 2 for e in calls), calls
    assert result["sample_size"] == (1 + N_FLARE_SITES) * MAX_SAMPLES, result["sample_size"]
    final = result["metrics"]["round 1"]
    assert len(final) == 2 and set(final["client 1"]) == set(sites), final  # org 0 + the Flare network
    print("fake reduce bridge: ok", flush=True)


def check_sub_central_result(result: dict) -> None:
    """Top-level result with the Flare network as one org that ran its own 2-round central."""
    assert result["sample_size"] == (1 + N_FLARE_SITES) * MAX_SAMPLES, result["sample_size"]
    final = result["metrics"]["round 1"]
    assert len(final) == 2, final  # org 0 + the Flare network as one org
    bridge_metrics = final["client 1"]  # the sub-central's own metrics: its rounds, per Flare site
    assert set(bridge_metrics) == {"round 0", "round 1"}, bridge_metrics
    assert len(bridge_metrics["round 1"]) == N_FLARE_SITES, bridge_metrics


def test_fake_sub_central_bridge():
    """Bridge that runs the sub-central in-process, its rounds on pretend sites."""
    sites = [f"site-{i + 1}" for i in range(N_FLARE_SITES)]
    calls, rounds = [], []

    def run_round(envelope: Envelope):
        rounds.append(envelope)
        return wrap_results([local(*envelope.args, **envelope.kwargs) for _ in sites], sites)

    def bridge(envelope: Envelope):
        calls.append(envelope)
        return run_sub_central(envelope.package, envelope.to_v6_input(), run_round)

    result = run_central(bridge, num_rounds=2, package="examples.mnist_sub_central")
    assert len(calls) == 2 and len(rounds) == 4, (len(calls), len(rounds))  # 2 sub-rounds per call
    check_sub_central_result(result)
    print("fake sub-central bridge: ok", flush=True)


MNIST_IMAGE = "onion-mnist:dev"


def site_config(i: int, docker: bool) -> dict:
    """Flare site i trains on MNIST partition i."""
    partition = str(PARTITIONS / f"partition_{i}")
    if docker:
        return {"runner": "docker", "allowed_images": ["onion-mnist:*"], "docker": {"pull": "never"},
                "mounts": {partition: "/mnt/mnist"}, "env": {"DATA_PATH": "/mnt/mnist"}}
    return {"python": sys.executable, "env": {"DATA_PATH": partition}}


def bridge_node_env(tmp: Path, sites: list[str], docker: bool = False) -> dict:
    """Env of a bridge node that runs Flare (SimEnv) with per-site MNIST partitions."""
    path = tmp / "sites.json"
    path.write_text(json.dumps({"sites": {site: site_config(i, docker) for i, site in enumerate(sites)}}))
    env = {"ONION_FLARE_ENV": "sim", "ONION_FLARE_N_CLIENTS": str(len(sites)),
           "ONION_NVFLARE_PYTHON": str(NVFLARE_PYTHON), "ONION_SITE_CONFIG": str(path)}
    if docker:
        # on a real node the image comes from the container token; MockClient has none
        env["ONION_IMAGE"] = MNIST_IMAGE
    return env


def test_flare_bridge(node_env: dict):
    """Real Flare (SimEnv) below the bridge node, generic Onion job, passthrough."""
    calls = []
    run_bridge_node = node_bridge(node_env)

    def bridge(envelope: Envelope):
        calls.append(envelope)
        return run_bridge_node(envelope)

    # org 0 trains on partition 2; the Flare sites on partitions 0, 1 (bridge node's site config)
    old = os.environ.get("DATA_PATH")
    os.environ["DATA_PATH"] = str(PARTITIONS / "partition_2")
    try:
        result = run_central(bridge, num_rounds=2)
    finally:
        os.environ.pop("DATA_PATH") if old is None else os.environ.__setitem__("DATA_PATH", old)

    assert len(calls) == 2, len(calls)  # one Flare job per top-level round
    assert result["sample_size"] == (1 + N_FLARE_SITES) * MAX_SAMPLES, result["sample_size"]
    final = result["metrics"]["round 1"]
    accs = [m["test_accuracy"] for m in final.values()]
    assert len(accs) == 1 + N_FLARE_SITES and len(set(accs)) == len(accs), final  # 3 different datasets
    print(f"v6 central -> bridge node -> flare: final round metrics {final}", flush=True)


def test_flare_bridge_reduce(node_env: dict):
    """Real Flare (SimEnv) below the bridge node, reduce mode: 2 sub-rounds of FedAvg on the Flare server."""
    calls = []
    run_bridge_node = node_bridge(node_env)

    def bridge(envelope: Envelope):
        calls.append(envelope)
        return run_bridge_node(envelope)

    old = os.environ.get("DATA_PATH")
    os.environ["DATA_PATH"] = str(PARTITIONS / "partition_2")
    try:
        result = run_central(bridge, num_rounds=2, package="examples.mnist_reduce")
    finally:
        os.environ.pop("DATA_PATH") if old is None else os.environ.__setitem__("DATA_PATH", old)

    assert len(calls) == 2 and all(e.mode is Mode.REDUCE for e in calls), calls
    assert result["sample_size"] == (1 + N_FLARE_SITES) * MAX_SAMPLES, result["sample_size"]
    final = result["metrics"]["round 1"]
    assert len(final) == 2, final  # org 0 + the Flare network as one org
    assert set(final["client 1"]) == {f"site-{i + 1}" for i in range(N_FLARE_SITES)}, final
    print(f"v6 central -> bridge node -> flare (reduce): final round metrics {final}", flush=True)


def test_flare_bridge_sub_central(node_env: dict):
    """Real Flare (SimEnv): the bridge node runs the example's central, its rounds in one Flare job."""
    calls = []
    run_bridge_node = node_bridge(node_env)

    def bridge(envelope: Envelope):
        calls.append(envelope)
        return run_bridge_node(envelope)

    old = os.environ.get("DATA_PATH")
    os.environ["DATA_PATH"] = str(PARTITIONS / "partition_2")
    try:
        result = run_central(bridge, num_rounds=2, package="examples.mnist_sub_central")
    finally:
        os.environ.pop("DATA_PATH") if old is None else os.environ.__setitem__("DATA_PATH", old)
    assert len(calls) == 2, len(calls)
    check_sub_central_result(result)
    print(f"v6 central -> bridge node (sub-central) -> flare: final round metrics "
          f"{result['metrics']['round 1']['client 0']}, Flare network: "
          f"{result['metrics']['round 1']['client 1']['round 1']}", flush=True)


def test_bridge_error(node_env: dict):
    """A failing algorithm on the Flare sites fails the bridge node's run, with the reason."""
    run = run_as_node("examples.echo", {"method": "nope"}, node_env)
    assert run.returncode != 0 and run.output is None, run.returncode
    assert "site-1" in run.log and "nope" in run.log, run.log
    print("bridge error reported: ok", flush=True)


if __name__ == "__main__":
    test_fake_passthrough_bridge()
    test_fake_reduce_bridge()
    test_fake_sub_central_bridge()
    if "--fast" not in sys.argv:
        docker = "--docker" in sys.argv
        if docker:
            from test.test_docker_executor import build_images
            build_images()
        with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
            node_env = bridge_node_env(Path(tmp), [f"site-{i + 1}" for i in range(N_FLARE_SITES)], docker)
            test_flare_bridge(node_env)
            test_flare_bridge_reduce(node_env)
            test_flare_bridge_sub_central(node_env)
            if not docker:
                test_bridge_error(node_env)
