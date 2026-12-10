"""Onion entrypoint for vantage6 algorithm images; replaces ``wrap_algorithm()``.

The Onion base image (the repo's ``Dockerfile``) has it as its ``CMD``::

    CMD ["python", "-m", "onion.v6.entrypoint"]

so an algorithm image built ``FROM`` it (``Dockerfile.example``) only sets ``PKG_NAME``.

What it does depends on the node:

- **Regular node / central container:** exactly what ``wrap_algorithm()`` does.
- **Bridge node** (``ONION_FLARE_*`` or ``ONION_V6_*`` bridge settings, e.g. through
  the node's algorithm env config; see :func:`onion.bridge.bridge_from_env`): runs the
  method's sub-central (:func:`onion.sub_central`) here, in the bridge container. Each
  of its rounds (``BridgeClient.task.create``) runs on the sites of the network below,
  through this node's bridge (:class:`onion.bridge.Bridge`): a Flare network
  (:class:`onion.bridge.flare.FlareBridge`, with the image's second, nvflare venv; one
  Flare job per bridge call) or a vantage6 network
  (:class:`onion.bridge.v6.V6Bridge`). Its return value is this run's result. A method
  without a sub-central fails: a bridge node has no data of its own, and only the
  user's code decides how its sites' results are combined. The kind of bridge is this
  node's own setting, so the bridge orgs of one collaboration can be of different kinds
  (e.g. a v6 one and a Flare one); a single node configured as both kinds fails.

Env vars on a bridge node (plain or base32-encoded like the node's own): the
``ONION_FLARE_*`` settings of :class:`~onion.bridge.flare.FlareBridge` or the
``ONION_V6_*`` settings of :class:`~onion.bridge.v6.V6Bridge`, plus

- ``ONION_IMAGE``: the algorithm image to put in the envelopes (optional; default: the
  image claim of the container's token)
"""
from __future__ import annotations

import os
import sys
import traceback

IMAGE = "ONION_IMAGE"


def env(name: str, default: str | None = None) -> str | None:
    """An env var set by the node, decoded if the node base32-encoded it."""
    from vantage6.algorithm.tools.util import get_env_var

    return get_env_var(name, default)


# --- bridge side: run the method's sub-central, its rounds on the network below ----

def decode_environ() -> None:
    """Decode the node's base32-encoded env vars in place, as ``wrap_algorithm()`` does.

    The bridge (its settings) and its subprocesses (the Flare job, and in simulation the
    sites) then see the plain values, e.g. ``ONION_SITE_CONFIG``.
    """
    for name in list(os.environ):
        os.environ[name] = env(name)


def run_bridge(package: str, input_data: dict) -> None:
    """Like ``wrap_algorithm()``, but runs the method's sub-central here, its rounds on
    the network below the bridge."""
    from vantage6.algorithm.tools.util import error, info
    from vantage6.common.serialization import serialize

    from onion.bridge import bridge_from_env
    from onion.v6.sub_central import run_sub_central

    try:
        with bridge_from_env() as bridge:  # one session (e.g. Flare job) for all rounds; closed here
            # image None: the image claim of the container's token (BridgeClient)
            result = run_sub_central(package, input_data, bridge, os.environ.get(IMAGE))
    except Exception as e:
        error(f"onion bridge: {type(e).__name__}: {e}")
        traceback.print_exc()
        sys.exit(1)
    with open(os.environ["OUTPUT_FILE"], "wb") as fp:
        fp.write(serialize(result))
    info("onion bridge: done")


def is_bridge_node() -> bool:
    from onion.bridge import bridge_from_env

    return bridge_from_env(env) is not None


def main() -> None:
    from vantage6.algorithm.tools.wrap import load_input, wrap_algorithm

    package = os.environ.get("PKG_NAME")  # set in the Dockerfile, not encoded
    if package and is_bridge_node():
        input_data = load_input(env("INPUT_FILE"))
        method = input_data.get("method")
        if method:  # a bridge node only bridges: every task runs a sub-central
            decode_environ()
            return run_bridge(package, input_data)
    wrap_algorithm()


if __name__ == "__main__":
    main()
