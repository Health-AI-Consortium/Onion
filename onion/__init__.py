"""Onion: hierarchical interoperability between federated learning platforms.

See archive/PLAN.md for the design.
"""
from onion.protocol import Envelope, Mode, flatten_results, is_bridge_result, wrap_results
from onion.reducible import fedavg, per_site, reducer, reducible, total
from onion.sub_central import sub_central

__all__ = ["Envelope", "Mode", "fedavg", "flatten_results", "is_bridge_result", "per_site", "reducer",
           "reducible", "sub_central", "total", "wrap_results"]
