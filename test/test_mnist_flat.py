"""Acceptance test, part 1: the MNIST example runs on a flat (mocked) v6 network
as a plain vantage6 algorithm (its ``@onion.sub_central`` does nothing there).

Run from the repo root: python -m test.test_mnist_flat
"""
from onion.v6.mock import MockClient, mock_datasets

N_ORGS = 2
CONFIG = {
    "num_rounds": 2,
    "participating_orgs": list(range(N_ORGS)),
    "seed": 7,
    "max_samples": 2000,  # keep the smoke test quick
}


def main():
    client = MockClient(mock_datasets(N_ORGS), "onion_mnist")
    task = client.task.create(
        input_={"method": "central", "kwargs": {"config": CONFIG}},
        organizations=[0],
    )
    (result,) = client.wait_for_results(task.get("id"))

    assert set(result) == {"model_weights", "sample_size", "metrics"}, result.keys()
    assert result["sample_size"] == N_ORGS * CONFIG["max_samples"]
    assert len(result["metrics"]) == CONFIG["num_rounds"]
    acc = [m["test_accuracy"] for m in result["metrics"][f"round {CONFIG['num_rounds'] - 1}"].values()]
    print(f"flat v6: final-round accuracies {acc}")


if __name__ == "__main__":
    main()
