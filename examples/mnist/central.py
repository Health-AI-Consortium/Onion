from typing import Any

from vantage6.algorithm.client import AlgorithmClient
from vantage6.algorithm.tools.decorators import algorithm_client

from .average import average
from .model import get_model
from .serialization import pt_to_dict


@algorithm_client
def central(client: AlgorithmClient, config: dict, model_weights: dict = None) -> Any:
    """FedAvg over ``config['participating_orgs']`` (default: all organizations) for
    ``config['num_rounds']`` rounds."""
    participating_orgs = config.get("participating_orgs") or [org["id"] for org in client.organization.list()]

    if model_weights is None:
        model_weights = pt_to_dict(get_model(config).get_weights())

    metrics = {}
    sample_sizes = []
    for round_ in range(config["num_rounds"]):
        task = client.task.create(
            input_={
                "method": "local",
                "kwargs": {"config": config, "model_weights": model_weights},
            },
            organizations=participating_orgs,
        )
        results = client.wait_for_results(task.get("id"))

        metrics[f"round {round_}"] = {
            f"client {i}": result["metrics"] for i, result in enumerate(results)
        }
        sample_sizes = [result["sample_size"] for result in results]
        model_weights = average([result["model_weights"] for result in results], sample_sizes)

    return {"model_weights": model_weights, "sample_size": int(sum(sample_sizes)), "metrics": metrics}
