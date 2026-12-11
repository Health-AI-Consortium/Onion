import onion

from .central import central
from .data import load_mnist
from .serialization import dict_to_pt, pt_to_dict
from .train import train_locally

SUB_ROUNDS = 2  # FedAvg rounds on a bridge node, among the sites of the network below


# participating_orgs: the top layer's ids mean nothing below; None: all sites
@onion.sub_central(central, overrides={"config": {"num_rounds": SUB_ROUNDS, "participating_orgs": None}})
def local(config: dict, model_weights: dict = None):
    """Train on this node's data, starting from ``model_weights`` (JSON dict) if given."""
    data = load_mnist()
    weights = dict_to_pt(model_weights) if model_weights else None
    results = train_locally(config, weights, data)
    results["model_weights"] = pt_to_dict(results["model_weights"])
    return results
