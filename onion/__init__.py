"""Onion: hierarchical interoperability between federated learning platforms.

See archive/PLAN.md for the design.
"""
from onion.protocol import Envelope
from onion.sub_central import sub_central

__all__ = ["Envelope", "sub_central"]
