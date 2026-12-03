"""Bridges: run an :class:`onion.Envelope` on the network one layer down.

- :mod:`~onion.bridge.flare`: v6 → Flare. ``FlareBridge`` (used by the v6 entrypoint on
  a bridge node) runs a Flare job script with the image's nvflare venv;
  ``run_flare_job`` is a dev shortcut from the repo.
- :mod:`~onion.bridge.v6`: v6 → v6.
"""
