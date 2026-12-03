"""The MNIST example in hierarchical reduce mode: the only Onion-specific code.

Same ``central`` and ``local`` as :mod:`examples.mnist`, but ``local`` is marked
:func:`onion.reducible`: below a bridge, the lower network runs ``SUB_ROUNDS`` rounds
of FedAvg among its own sites and returns one model (summed sample size), so the top
layer's ``central`` sees the whole lower network as one org.

In a real algorithm you would put the decorator on ``local`` itself; this package
wraps it so that :mod:`examples.mnist` stays free of Onion code.
"""
import onion

from examples.mnist import local as _local

SUB_ROUNDS = 2

local = onion.reducible(
    reduce=onion.fedavg(weights="model_weights", by="sample_size"),
    feedback={"model_weights": "model_weights"},
    sub_rounds=SUB_ROUNDS,
)(_local)

try:
    from examples.mnist import central
except ImportError:  # vantage6 is not installed (e.g. the nvflare environment)
    pass

__all__ = ["central", "local"]
