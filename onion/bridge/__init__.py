"""Bridges: run an :class:`onion.Envelope` on the network one layer down.

- :mod:`~onion.bridge.flare`: v6 → Flare. ``FlareBridge`` runs Onion's Flare job script
  with the image's nvflare venv.
- :mod:`~onion.bridge.v6`: v6 → v6. ``V6Bridge`` runs each round as a task on a lower
  vantage6 server.

Each bridge reads its settings from env vars, has ``configured`` (is this node that kind
of bridge node) and ``rounds()``: a context manager that yields the network below
(:class:`onion.v6.sub_central.LowerNetwork`) for one bridge call.
"""
from __future__ import annotations

import os
from typing import Callable


def bridge_from_env(getenv: Callable[[str], str | None] = os.environ.get):
    """The bridge this node is configured as (``FlareBridge`` or ``V6Bridge``), or None
    on a regular node. ``ValueError`` if both are configured, or one is misconfigured."""
    from onion.bridge.flare import FlareBridge
    from onion.bridge.v6 import V6Bridge

    bridges = [bridge for bridge in (FlareBridge(getenv), V6Bridge(getenv)) if bridge.configured]
    if len(bridges) > 1:
        raise ValueError("this node is configured as both a Flare bridge (ONION_FLARE_*) and a vantage6 "
                         "bridge (ONION_V6_*); set only one")
    return bridges[0] if bridges else None
