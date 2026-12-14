import onion

from .central import central
from .data import load_mnist
from .serialization import dict_to_pt, pt_to_dict
from .train import train_locally


# On a bridge node, config["num_rounds"] is already the top layer's sub_rounds (central
# sets it). participating_orgs: the top layer's ids mean nothing below; None: all sites
@onion.sub_central(central, overrides={"config": {"participating_orgs": None}})
def local(config: dict, model_weights: dict = None):
    """Train on this node's data, starting from ``model_weights`` (JSON dict) if given."""
    data = load_mnist()
    weights = dict_to_pt(model_weights) if model_weights else None
    results = train_locally(config, weights, data)
    results["model_weights"] = pt_to_dict(results["model_weights"])
    return results
