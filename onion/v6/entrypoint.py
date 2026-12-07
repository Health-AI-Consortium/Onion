"""Onion entrypoint for vantage6 algorithm images; replaces ``wrap_algorithm()``.

The only change to a user's Dockerfile (``pip install onion`` aside)::

    CMD python -m onion.v6.entrypoint

What it does depends on the node:

- **Regular node / central container:** exactly what ``wrap_algorithm()`` does.
- **Bridge node** (``ONION_FLARE_STARTUP_KIT`` or ``ONION_FLARE_ENV`` set, e.g. through
  the node's algorithm env config): runs the method's sub-central
  (:func:`onion.sub_central`) here, in the bridge container. Each of its rounds runs on
  every site of the Flare network below (:class:`onion.bridge.flare.FlareBridge`, with
  the image's second, nvflare venv), all in one Flare job; its return value is this
  run's result. A method without a sub-central fails: a bridge node has no data of its
  own, and only the user's code decides how its sites' results are combined.

Env vars on a bridge node (plain or base32-encoded like the node's own): the
``ONION_FLARE_*`` settings of :class:`~onion.bridge.flare.FlareBridge`, plus

- ``ONION_IMAGE``: the algorithm image to put in the envelopes (optional; default: the
  image claim of the container's token)
"""
from __future__ import annotations

import base64
import json
import os
import sys
import traceback
from typing import Any

from onion.protocol import Envelope

IMAGE = "ONION_IMAGE"


def env(name: str, default: str | None = None) -> str | None:
    """An env var set by the node, decoded if the node base32-encoded it."""
    from vantage6.algorithm.tools.util import get_env_var

    return get_env_var(name, default)


# --- bridge side: run the method's sub-central, its rounds on the Flare network ----

def make_envelope(input_data: dict, package: str, image: str | None = None,
                  sites: list[str] | None = None) -> Envelope:
    """The envelope for a task input: one round on ``sites`` below (None: all)."""
    return Envelope.from_v6_input(input_data, image=image, package=package, sites=sites)


def image_from_token(token_file: str | None) -> str | None:
    """The ``image`` claim of the container token (a JWT), without verifying it."""
    if not token_file or not os.path.exists(token_file):
        return None
    try:
        with open(token_file) as fp:
            payload = fp.read().strip().split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception:
        return None
    for scope in (claims, claims.get("sub"), claims.get("identity")):
        if isinstance(scope, dict) and scope.get("image"):
            return scope["image"]
    return None


def decode_environ() -> None:
    """Decode the node's base32-encoded env vars in place, as ``wrap_algorithm()`` does.

    The bridge's subprocesses (the Flare job, and in simulation the sites) then see the
    plain values, e.g. ``ONION_SITE_CONFIG``.
    """
    for name in list(os.environ):
        os.environ[name] = env(name)


def run_sub_central_on_flare(input_data: dict, package: str, image: str | None = None) -> Any:
    """Run the method's sub-central here, its rounds on the Flare network (one Flare job)."""
    from onion.bridge.flare import FlareBridge
    from onion.v6.sub_central import run_sub_central

    with FlareBridge().rounds() as network:
        return run_sub_central(package, input_data, network, image)


def run_bridge(package: str, input_data: dict) -> None:
    """Like ``wrap_algorithm()``, but runs the method's sub-central, its rounds below the bridge."""
    from vantage6.algorithm.tools.util import error, info
    from vantage6.common.serialization import serialize

    from onion.v6.sub_central import sub_central_of

    image = os.environ.get(IMAGE) or image_from_token(os.environ.get("TOKEN_FILE"))
    method = input_data.get("method")
    try:
        settings = sub_central_of(package, method)
        if settings is None:
            raise ValueError(f"{package}.{method} has no @onion.sub_central; a bridge node only runs "
                             "sub-centrals (mark the function the top layer sends to this org, e.g. "
                             "local, with @onion.sub_central(central))")
        central = settings["central"]
        info(f"onion bridge: running {package}.{method}'s sub-central "
             f"{central.__module__}.{central.__qualname__} here, its rounds on the Flare network")
        result = run_sub_central_on_flare(input_data, package, image)
    except Exception as e:
        error(f"onion bridge: {type(e).__name__}: {e}")
        traceback.print_exc()
        sys.exit(1)
    with open(os.environ["OUTPUT_FILE"], "wb") as fp:
        fp.write(serialize(result))
    info("onion bridge: done")


def is_bridge_node() -> bool:
    from onion.bridge.flare import FlareBridge

    return FlareBridge(env).configured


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
