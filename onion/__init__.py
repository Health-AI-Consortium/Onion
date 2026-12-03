"""Onion: hierarchical interoperability between federated learning platforms.

See PLAN.md for the design.
"""
from onion.protocol import Envelope, Mode, flatten_results, is_bridge_result, wrap_results
from onion.reducible import fedavg, per_site, reducer, reducible, total

__all__ = ["Envelope", "Mode", "fedavg", "flatten_results", "is_bridge_result", "per_site", "reducer",
           "reducible", "total", "wrap_results"]
