"""Shared by the MNIST chain tests (v6 central → v6 local + bridge org(s) → network(s)
below): the mocked top layer and the checks on its result."""
from pathlib import Path

from onion.v6.mock import Bridge, MockClient, mock_datasets

ROOT = Path(__file__).resolve().parents[1]
PARTITIONS = ROOT / "test" / "test_data" / "MNIST" / "partitions"
REGULAR_ORG, BRIDGE_ORG = 0, 1
MAX_SAMPLES = 1000


def run_central(bridges: dict[int, Bridge], num_rounds: int, package: str = "onion_mnist",
                sub_rounds: int | None = None) -> dict:
    """The example's ``central`` on a mocked top layer: org 0 regular, each org in
    ``bridges`` a bridge org (``bridges[org](envelope)`` gives its result). The bridge
    orgs can be of different kinds (e.g. one v6, one Flare): each is its own node.
    ``sub_rounds``: the bridges' rounds below (None: the example's default, 2)."""
    orgs = [REGULAR_ORG, *sorted(bridges)]
    config = {
        "num_rounds": num_rounds,
        "participating_orgs": orgs,
        "seed": 7,
        "max_samples": MAX_SAMPLES,  # keep it quick
    }
    if sub_rounds is not None:
        config["sub_rounds"] = sub_rounds
    client = MockClient(mock_datasets(max(orgs) + 1), package, bridges=bridges)
    task = client.task.create(input_={"method": "central", "kwargs": {"config": config}},
                              organizations=[REGULAR_ORG])
    (result,) = client.wait_for_results(task.get("id"))
    assert set(result) == {"model_weights", "sample_size", "metrics"}, result.keys()
    assert len(result["metrics"]) == num_rounds, result["metrics"].keys()
    return result


def check_sub_central_result(result: dict, n_sites: dict[int, int], sub_rounds: int = 2) -> None:
    """Top-level result with each network below (``n_sites``: bridge org -> its number
    of sites) as one org that ran its own ``sub_rounds``-round central."""
    assert result["sample_size"] == (1 + sum(n_sites.values())) * MAX_SAMPLES, result["sample_size"]
    final = result["metrics"]["round 1"]
    assert len(final) == 1 + len(n_sites), final  # org 0 + each network below as one org
    # client i: the i-th participating org (org 0, then the bridge orgs in id order)
    for i, org in enumerate(sorted(n_sites), start=1):
        bridge_metrics = final[f"client {i}"]  # the sub-central's own metrics: its rounds, per site below
        assert set(bridge_metrics) == {f"round {r}" for r in range(sub_rounds)}, (org, bridge_metrics)
        assert len(bridge_metrics[f"round {sub_rounds - 1}"]) == n_sites[org], (org, bridge_metrics)
