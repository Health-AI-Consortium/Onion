"""Shared by the MNIST chain tests (v6 central → v6 local + bridge org → network below):
the mocked top layer and the checks on its result."""
from pathlib import Path

from onion.v6.mock import MockClient, mock_datasets

ROOT = Path(__file__).resolve().parents[1]
PARTITIONS = ROOT / "test" / "test_data" / "MNIST" / "partitions"
REGULAR_ORG, BRIDGE_ORG = 0, 1
MAX_SAMPLES = 1000


def run_central(bridge, num_rounds: int, package: str = "examples.mnist_sub_central") -> dict:
    """The example's ``central`` on a mocked top layer: org 0 regular, org 1 the bridge
    (``bridge(envelope)`` gives its result)."""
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


def check_sub_central_result(result: dict, n_sites: int) -> None:
    """Top-level result with the network below as one org that ran its own 2-round central."""
    assert result["sample_size"] == (1 + n_sites) * MAX_SAMPLES, result["sample_size"]
    final = result["metrics"]["round 1"]
    assert len(final) == 2, final  # org 0 + the network below as one org
    bridge_metrics = final["client 1"]  # the sub-central's own metrics: its rounds, per site below
    assert set(bridge_metrics) == {"round 0", "round 1"}, bridge_metrics
    assert len(bridge_metrics["round 1"]) == n_sites, bridge_metrics
