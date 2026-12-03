"""Full chain: v6 central → v6 local + bridge org → Flare server → Flare clients.

    user task ──> examples.mnist.central (top layer, mocked v6)
                    ├─ org 0: examples.mnist.local                  (regular v6 node)
                    └─ org 1: bridge ──> run_flare_job ──> OnionController (Flare server)
                                                             ├─ site-1: OnionExecutor → examples.mnist.local
                                                             └─ site-2: OnionExecutor → examples.mnist.local

The bridge org is mocked (``MockClient(bridges=...)``), standing in for the bridge
detection of PLAN.md phase 4. The Flare side is fully generic: nothing in it is
specific to the MNIST example. Passthrough mode: the central sees one result per
Flare site, so it averages over 3 "clients". Every top-level round starts one Flare
job. Each site (and org 0) trains on its own MNIST partition.

Run from the repo root: python -m test.test_mnist_v6_central_flare
(add --fast to only run the in-process fake bridge: a few seconds, no Flare and no
MNIST partitions needed)
"""
import json
import os
import sys
import tempfile
from pathlib import Path

from examples.mnist import local
from onion.bridge.flare import run_flare_job
from onion.protocol import Envelope, wrap_results
from onion.v6.mock import MockClient, mock_datasets

PARTITIONS = Path(__file__).resolve().parent / "test_data" / "MNIST" / "partitions"
N_FLARE_SITES = 2
REGULAR_ORG, BRIDGE_ORG = 0, 1
MAX_SAMPLES = 1000


def run_central(bridge, num_rounds: int) -> dict:
    config = {
        "num_rounds": num_rounds,
        "participating_orgs": [REGULAR_ORG, BRIDGE_ORG],
        "seed": 7,
        "max_samples": MAX_SAMPLES,  # keep it quick
        "sub_rounds": 1,  # Flare rounds per top-level round
    }
    client = MockClient(mock_datasets(2), "examples.mnist", bridges={BRIDGE_ORG: bridge})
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


def test_flare_bridge():
    """Real Flare (SimEnv) below the bridge org, generic Onion job, passthrough."""
    sites = [f"site-{i + 1}" for i in range(N_FLARE_SITES)]
    with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
        # per-site data for the Flare sites (partitions 0, 1); org 0 trains on partition 2
        site_config = Path(tmp) / "sites.json"
        site_config.write_text(json.dumps({"sites": {
            site: {"python": sys.executable, "env": {"DATA_PATH": str(PARTITIONS / f"partition_{i}")}}
            for i, site in enumerate(sites)
        }}))
        calls = []

        def bridge(envelope: Envelope):
            calls.append(envelope)
            return run_flare_job(envelope, N_FLARE_SITES)

        env = {"ONION_SITE_CONFIG": str(site_config), "DATA_PATH": str(PARTITIONS / "partition_2")}
        old_env = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            result = run_central(bridge, num_rounds=2)
        finally:
            for k, v in old_env.items():
                os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)

    assert len(calls) == 2, len(calls)  # one Flare job per top-level round
    assert result["sample_size"] == (1 + N_FLARE_SITES) * MAX_SAMPLES, result["sample_size"]
    final = result["metrics"]["round 1"]
    accs = [m["test_accuracy"] for m in final.values()]
    assert len(accs) == 1 + N_FLARE_SITES and len(set(accs)) == len(accs), final  # 3 different datasets
    print(f"v6 central -> flare: final round metrics {final}", flush=True)


def test_bridge_error():
    """A failing algorithm on the Flare sites surfaces as an error at the bridge."""
    try:
        run_flare_job(Envelope(method="nope", package="examples.echo"), N_FLARE_SITES)
    except RuntimeError as e:
        assert "site-1" in str(e) and "nope" in str(e), e
        print("bridge error reported: ok", flush=True)
        return
    raise AssertionError("expected RuntimeError")


if __name__ == "__main__":
    test_fake_passthrough_bridge()
    if "--fast" not in sys.argv:
        test_flare_bridge()
        test_bridge_error()
