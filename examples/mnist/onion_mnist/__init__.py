"""MNIST example: FedAvg on a small PyTorch CNN, as a vantage6 algorithm with Onion.

Entry points (``PKG_NAME=onion_mnist``): ``central`` (orchestrates rounds, FedAvg)
and ``local`` (trains on this node's data). ``local`` is marked
:func:`onion.sub_central`, the only Onion-specific code: on a regular node it runs as
is; on a bridge node, ``central`` runs there instead (``config["sub_rounds"]`` rounds, default
2, of FedAvg among all sites of the network below) and returns one model, so the top layer's
``central`` sees the whole lower network as one org.

Onion and vantage6 come from the Onion base image; this package only brings its own
dependencies (``pyproject.toml``).
"""
from .central import central
from .local import local

__all__ = ["central", "local"]
