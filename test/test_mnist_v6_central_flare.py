"""Full chain: v6 central → v6 local + bridge org → Flare server → Flare clients.

    user task ──> examples.mnist.central (top layer, mocked v6)
                    ├─ org 0: examples.mnist.local      (regular v6 node)
                    └─ org 1: bridge node (onion.v6.entrypoint): examples.mnist.central as sub-central
                                └─ each round ──> OnionController (Flare server)
                                                    ├─ site-1: OnionExecutor → examples.mnist.local
                                                    └─ site-2: OnionExecutor → examples.mnist.local

The top layer is mocked v6 (``MockClient``). For its bridge org, the real entrypoint
runs as a subprocess, set up like a vantage6 bridge node (``onion.v6.mock.node_bridge``):
it runs the generic Flare job with the nvflare venv (``ONION_NVFLARE_PYTHON``) in the
Flare simulator (``ONION_FLARE_ENV=sim``). The Flare side is fully generic:
nothing in it is specific to the MNIST example. Each site (and org 0) trains on its own
MNIST partition.

The package is ``examples.mnist_sub_central``, whose ``local`` is
``@onion.sub_central(central)``: the bridge node runs the example's own ``central``
(2 rounds of FedAvg over the Flare sites, both in one Flare job) and returns one model,
so the top-level central sees 2 "clients": org 0 and the whole Flare network. Every
top-level round starts one Flare job.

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

from onion.protocol import Envelope
from onion.v6.mock import InProcessNetwork, MockClient, mock_datasets, node_bridge, run_as_node
from onion.v6.sub_central import run_sub_central

ROOT = Path(__file__).resolve().parents[1]
PARTITIONS = ROOT / "test" / "test_data" / "MNIST" / "partitions"
NVFLARE_PYTHON = Path(os.environ.get("ONION_NVFLARE_ENV", ROOT / ".venv-nvf")) / "bin" / "python"
N_FLARE_SITES = 2
REGULAR_ORG, BRIDGE_ORG = 0, 1
MAX_SAMPLES = 1000


def run_central(bridge, num_rounds: int, package: str = "examples.mnist_sub_central") -> dict:
    config = {
        "num_rounds": num_rounds,
        "participating_orgs": [REGULAR_ORG, BRIDGE_ORG],
        "seed": 7,
        "max_samples": MAX_SAMPLES,  # keep it quick
    }
    client = MockClient(mock_datasets(2), package, bridges={BRIDGE_ORG: bridge})
    task = client.task.create(input_={"method": "central", "kwargs": {"config": config}},
                              organizations=[REGULAR_ORG])
    (result,) = client.wait_for_results(task.get("id"))
    assert set(result) == {"model_weights", "sample_size", "metrics"}, result.keys()
    assert len(result["metrics"]) == num_rounds, result["metrics"].keys()
    return result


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
    network = InProcessNetwork([f"site-{i + 1}" for i in range(N_FLARE_SITES)])
    calls = []

    def bridge(envelope: Envelope):
        calls.append(envelope)
        return run_sub_central(envelope.package, envelope.to_v6_input(), network)

    result = run_central(bridge, num_rounds=2)
    assert len(calls) == 2 and len(network.envelopes) == 4, (len(calls), len(network.envelopes))  # 2 per call
    assert all(e.sites == network.sites() for e in network.envelopes), network.envelopes  # all sites below
    check_sub_central_result(result)
    print("fake sub-central bridge: ok", flush=True)


MNIST_IMAGE = "onion-mnist:dev"


def site_config(i: int, docker: bool) -> dict:
    """Flare site i trains on MNIST partition i."""
    partition = str(PARTITIONS / f"partition_{i}")
    if docker:
        return {"runner": "docker", "allowed_images": ["onion-mnist"], "docker": {"pull": "never"},
                "mounts": {partition: "/mnt/mnist"}, "env": {"DATA_PATH": "/mnt/mnist"}}
    return {"runner": "python", "python": sys.executable, "allowed_packages": ["^examples\\."],
            "env": {"DATA_PATH": partition}}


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
        result = run_central(bridge, num_rounds=2)
    finally:
        os.environ.pop("DATA_PATH") if old is None else os.environ.__setitem__("DATA_PATH", old)
    assert len(calls) == 2, len(calls)
    check_sub_central_result(result)
    print(f"v6 central -> bridge node (sub-central) -> flare: final round metrics "
          f"{result['metrics']['round 1']['client 0']}, Flare network: "
          f"{result['metrics']['round 1']['client 1']['round 1']}", flush=True)


def test_site_subset(node_env: dict):
    """A sub-central that runs on one of the two Flare sites (organization 2 = site-2)."""
    run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": 0, "org_ids": [2]}}, node_env)
    assert run.returncode == 0, run.log[-2000:]
    assert run.output == {"value": 2.0, "n": 1, "rounds": 2, "sites": 1}, run.output
    print("sub-central on one of two Flare sites: ok", flush=True)


def test_bridge_error(node_env: dict):
    """A failing algorithm on the Flare sites fails the bridge node's run, with the reason."""
    run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": "x"}}, node_env)
    assert run.returncode != 0 and run.output is None, run.returncode
    assert "site-1" in run.log and "examples.echo.walk" in run.log, run.log
    print("bridge error reported: ok", flush=True)


if __name__ == "__main__":
    test_fake_sub_central_bridge()
    if "--fast" not in sys.argv:
        docker = "--docker" in sys.argv
        if docker:
            from test.test_docker_executor import build_images
            build_images()
        with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
            node_env = bridge_node_env(Path(tmp), [f"site-{i + 1}" for i in range(N_FLARE_SITES)], docker)
            test_flare_bridge_sub_central(node_env)
            if not docker:
                test_site_subset(node_env)
                test_bridge_error(node_env)
