"""Onion: hierarchical interoperability between federated learning platforms.

See README.md for the design, archive/HISTORY.md for how it came about.
"""
from onion.protocol import Envelope
from onion.sub_central import sub_central

__all__ = ["Envelope", "sub_central"]
