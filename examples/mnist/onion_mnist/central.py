from typing import Any

import torch

from vantage6.algorithm.client import AlgorithmClient
from vantage6.algorithm.tools.decorators import algorithm_client

from .average import average
from .model import base_NN
from .serialization import pt_to_dict


@algorithm_client
def central(client: AlgorithmClient, config: dict, model_weights: dict = None) -> Any:
    """FedAvg over ``config['participating_orgs']`` (default: all organizations) for
    ``config['num_rounds']`` rounds.

    ``config['sub_rounds']`` (default 2): the rounds a bridge org runs among the sites
    of the network below. ``local`` gets it as its ``num_rounds``, which only the
    bridge's sub-central reads, so it can change per task without rebuilding the image."""
    participating_orgs = config.get("participating_orgs") or [org["id"] for org in client.organization.list()]

    if model_weights is None:
        torch.manual_seed(config.get("seed", 7))  # same initial model in every run
        model_weights = pt_to_dict(base_NN().get_weights())

    metrics = {}
    sample_sizes = []
    # num_rounds for the sub-central on a bridge node; local itself ignores it
    local_config = {**config, "num_rounds": config.get("sub_rounds", 2)}
    for round_ in range(config["num_rounds"]):
        task = client.task.create(
            input_={
                "method": "local",
                "kwargs": {"config": local_config, "model_weights": model_weights},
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
