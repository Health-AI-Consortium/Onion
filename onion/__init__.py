"""Onion: hierarchical interoperability between federated learning platforms.

See PLAN.md for the design.
"""
from onion.protocol import Envelope, Mode, flatten_results, is_bridge_result, wrap_results

__all__ = ["Envelope", "Mode", "flatten_results", "is_bridge_result", "wrap_results"]
