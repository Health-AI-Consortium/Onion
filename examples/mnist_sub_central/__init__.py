"""The MNIST example with a sub-central: the only Onion-specific code.

Same ``central`` and ``local`` as :mod:`examples.mnist`, but ``local`` is marked
:func:`onion.sub_central`: on a bridge node, the example's own ``central`` runs there
(``SUB_ROUNDS`` rounds of FedAvg among all of the lower network's sites, all in one
Flare job)
and returns one model, so the top layer's ``central`` sees the whole lower network as
one org.

In your own algorithm you would put the decorator on ``local``'s definition; here
``local`` delegates to :mod:`examples.mnist` so that package stays free of Onion code.
"""
import onion

from examples.mnist import central
from examples.mnist.local import local as mnist_local

SUB_ROUNDS = 2


# participating_orgs: the top layer's ids mean nothing below; None: all sites
@onion.sub_central(central, overrides={"config": {"num_rounds": SUB_ROUNDS, "participating_orgs": None}})
def local(config: dict, model_weights: dict = None):
    return mnist_local(config, model_weights)


__all__ = ["central", "local"]
