"""The MNIST example in hierarchical reduce mode: the only Onion-specific code.

Same ``central`` and ``local`` as :mod:`examples.mnist`, but ``local`` is marked
:func:`onion.reducible`: below a bridge, the lower network runs ``SUB_ROUNDS`` rounds
of FedAvg among its own sites and returns one model (summed sample size), so the top
layer's ``central`` sees the whole lower network as one org.

In your own algorithm you would put the decorator on ``local``'s definition; here
``local`` delegates to :mod:`examples.mnist` so that package stays free of Onion code.
"""
import onion

from examples.mnist.local import local as mnist_local

SUB_ROUNDS = 2


@onion.reducible(
    reduce=onion.fedavg(weights="model_weights", by="sample_size"),
    feedback={"model_weights": "model_weights"},
    sub_rounds=SUB_ROUNDS,
)
def local(config: dict, model_weights: dict = None):
    return mnist_local(config, model_weights)


try:
    from examples.mnist import central
except ImportError:  # vantage6 is not installed (e.g. the nvflare environment)
    pass

__all__ = ["central", "local"]
