"""Bridges: run an :class:`onion.Envelope` on the network one layer down.

- :mod:`~onion.bridge.flare`: v6 → Flare. ``FlareBridge`` runs Onion's Flare job script
  with the image's nvflare venv.
- :mod:`~onion.bridge.v6`: v6 → v6. ``V6Bridge`` runs each round as a task on a lower
  vantage6 server.

Each bridge is a :class:`~onion.bridge.base.Bridge`, the network below as
:class:`onion.v6.sub_central.BridgeClient` uses it: ``run(envelope)`` (one round),
``sites()`` and ``close()``, for one bridge call. Each also reads its settings from env
vars and has ``configured`` (is this node that kind of bridge node). A new kind of
bridge subclasses ``Bridge`` and gets an entry in :func:`bridge_from_env`.
"""
from __future__ import annotations

import os
from typing import Callable

from onion.bridge.base import Bridge

__all__ = ["Bridge", "bridge_from_env"]


def bridge_from_env(getenv: Callable[[str], str | None] = os.environ.get) -> Bridge | None:
    """The bridge this node is configured as (``FlareBridge`` or ``V6Bridge``), or None
    on a regular node. ``ValueError`` if both are configured, or one is misconfigured.
    Nothing starts until the bridge's first round."""
    from onion.bridge.flare import FlareBridge
    from onion.bridge.v6 import V6Bridge

    bridges = [bridge for bridge in (FlareBridge(getenv), V6Bridge(getenv)) if bridge.configured]
    if len(bridges) > 1:
        raise ValueError("this node is configured as both a Flare bridge (ONION_FLARE_*) and a vantage6 "
                         "bridge (ONION_V6_*); set only one")
    return bridges[0] if bridges else None
