"""Onion entrypoint for vantage6 algorithm images; replaces ``wrap_algorithm()``.

The only change to a user's Dockerfile (``pip install onion`` aside)::

    CMD python -m onion.v6.entrypoint

What it does depends on the node:

- **Regular node / central container:** exactly what ``wrap_algorithm()`` does, plus
  flattening of bridge results. ``AlgorithmClient.Result.from_task`` (and so
  ``wait_for_results``) replaces each wrapped bridge result by the per-site results it
  contains, so the user's ``central`` sees every lower-layer site as an extra org.
- **Bridge node** (``ONION_FLARE_STARTUP_KIT`` or ``ONION_FLARE_ENV`` set, e.g. through
  the node's algorithm env config): the task is not run here. It becomes an
  :class:`~onion.protocol.Envelope` and runs as a Flare job on every site of the lower
  network (:class:`onion.bridge.flare.FlareBridge`, with the image's second, nvflare
  venv); the wrapped per-site results become this run's result. If the method has an
  :func:`onion.sub_central`, that function runs here instead, and each of its rounds
  runs on the Flare network, all in one Flare job (:mod:`onion.v6.sub_central`).

Env vars on a bridge node (plain or base32-encoded like the node's own): the
``ONION_FLARE_*`` settings of :class:`~onion.bridge.flare.FlareBridge`, plus

- ``ONION_IMAGE``: the algorithm image to put in the envelope (optional; default: the
  image claim of the container's token)
"""
from __future__ import annotations

import base64
import importlib
import json
import os
import sys
import traceback
from typing import Any

from onion.protocol import Envelope, Mode, flatten_results
from onion.reducible import reduce_settings

IMAGE = "ONION_IMAGE"


def env(name: str, default: str | None = None) -> str | None:
    """An env var set by the node, decoded if the node base32-encoded it."""
    from vantage6.algorithm.tools.util import get_env_var

    return get_env_var(name, default)


# --- central side: flatten bridge results -------------------------------------

def install_flattening() -> None:
    """Patch ``AlgorithmClient.Result.from_task`` to flatten bridge results. Idempotent."""
    from vantage6.algorithm.client import AlgorithmClient

    original = AlgorithmClient.Result.from_task
    if getattr(original, "_onion_flattening", False):
        return

    def from_task(self, task_id: int) -> list:
        return flatten_results(original(self, task_id))

    from_task._onion_flattening = True
    from_task.__doc__ = original.__doc__
    AlgorithmClient.Result.from_task = from_task


# --- bridge side: run the task on the Flare network ----------------------------

def make_envelope(input_data: dict, package: str, image: str | None = None) -> Envelope:
    """The envelope for a task input: passthrough, or reduce if the method is
    :func:`onion.reducible`."""
    function = getattr(importlib.import_module(package), input_data["method"], None)
    settings = reduce_settings(function)
    if settings is None:
        return Envelope.from_v6_input(input_data, image=image, package=package)
    return Envelope.from_v6_input(input_data, image=image, package=package, mode=Mode.REDUCE, **settings)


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


def forward(input_data: dict, package: str, image: str | None = None) -> Any:
    """Run a task input on the network below this bridge node.

    Returns the wrapped per-site results (passthrough), or one reduced result if the
    method is :func:`onion.reducible`.
    """
    from onion.bridge.flare import FlareBridge

    with FlareBridge().rounds() as run_round:  # a Flare job with one round
        return run_round(make_envelope(input_data, package, image))


def run_sub_central_on_flare(input_data: dict, package: str, image: str | None = None) -> Any:
    """Run the method's sub-central here, its rounds on the Flare network (one Flare job)."""
    from onion.bridge.flare import FlareBridge
    from onion.v6.sub_central import run_sub_central

    with FlareBridge().rounds() as run_round:
        return run_sub_central(package, input_data, run_round, image)


def run_bridge(package: str, input_data: dict) -> None:
    """Like ``wrap_algorithm()``, but the method runs below the bridge instead of here."""
    from vantage6.algorithm.tools.util import error, info
    from vantage6.common.serialization import serialize

    from onion.v6.sub_central import sub_central_of

    image = os.environ.get(IMAGE) or image_from_token(os.environ.get("TOKEN_FILE"))
    method = input_data.get("method")
    settings = sub_central_of(package, method)
    try:
        if settings is not None:
            central = settings["central"]
            info(f"onion bridge: running {package}.{method}'s sub-central "
                 f"{central.__module__}.{central.__qualname__} here, its rounds on the Flare network")
            result = run_sub_central_on_flare(input_data, package, image)
        else:
            info(f"onion bridge: running {package}.{method} on the Flare network")
            result = forward(input_data, package, image)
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
        if method:  # a bridge node only bridges: every task goes to the network below
            decode_environ()
            return run_bridge(package, input_data)
    install_flattening()
    wrap_algorithm()


if __name__ == "__main__":
    main()
