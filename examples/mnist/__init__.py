"""MNIST example: a plain vantage6 algorithm with no Onion-specific code.

Entry points for vantage6's ``wrap_algorithm`` (PKG_NAME=examples.mnist):
``central`` (orchestrates rounds, FedAvg) and ``local`` (trains on this node's data).

Onion must be able to run this unmodified on a flat v6 network and on v6 → Flare
(see archive/PLAN.md).
"""
from .local import local

try:
    from .central import central
except ModuleNotFoundError as e:
    # vantage6 is not installed (e.g. the nvflare environment): only `local` is available
    if not (e.name or "").startswith("vantage6"):
        raise

__all__ = ["central", "local"]
