"""Opt-in sub-central: the user's own orchestration, one layer down (archive/PLAN.md phase 8).

::

    import onion
    from .central import central

    @onion.sub_central(central, overrides={"config": {"num_rounds": 2}})
    @data(1)
    def local(df, config, model_weights=None): ...

The decorator changes nothing about how ``local`` runs on a regular node. On a bridge
node, the Onion entrypoint doesn't forward ``local`` to the network below; it runs
``central`` there instead, in the bridge container, with the kwargs the top layer sent
to ``local`` (merged with ``overrides``) and a stand-in client
(:class:`onion.v6.sub_central.BridgeClient`): each ``client.task.create`` is one round
on all sites of the lower network, and ``client.wait_for_results`` returns one result
per site. Whatever ``central`` returns is the bridge's result, so it must look like
what ``local`` returns: the top layer sees the whole lower network as one org.

Unlike :func:`onion.reducible`, the logic is the user's own code and runs on the bridge
node, not on the lower network's server; the user's code there sees every site's
result (as the top layer does in passthrough mode). A function can be reducible or
have a sub-central, not both.
"""
from __future__ import annotations

import functools
from typing import Any, Callable

from onion.reducible import REDUCE_ATTR

SUB_CENTRAL_ATTR = "__onion_sub_central__"


def sub_central(central: Callable, overrides: dict | None = None) -> Callable:
    """Run ``central`` on a bridge node instead of forwarding the decorated function.

    Args:
        central: the orchestrating function, e.g. the package's ``central``; plain
            (``central(client, *args, **kwargs)``) or ``@algorithm_client``.
        overrides: merged into the kwargs on the bridge node (nested dicts are merged),
            e.g. ``{"config": {"num_rounds": 2}}`` for fewer rounds one layer down.
    """
    if not callable(central):
        raise TypeError("central must be a function, e.g. the package's central")
    if overrides is not None and not isinstance(overrides, dict):
        raise TypeError("overrides must be a dict of kwargs")
    settings = {"central": central, "overrides": dict(overrides or {})}

    def decorate(fn: Callable) -> Callable:
        if getattr(fn, REDUCE_ATTR, None) is not None:
            raise TypeError(f"{fn.__name__} is already onion.reducible; use one of the two")

        @functools.wraps(fn)  # keeps other decorators' markers, e.g. @data's
        def wrapper(*args, **kwargs):
            return fn(*args, **kwargs)

        setattr(wrapper, SUB_CENTRAL_ATTR, settings)
        return wrapper

    return decorate


def sub_central_settings(fn: Any) -> dict | None:
    """The settings :func:`sub_central` attached to ``fn``, if any."""
    return getattr(fn, SUB_CENTRAL_ATTR, None)


def merge(base: dict, overrides: dict) -> dict:
    """``base`` with ``overrides`` applied; nested dicts are merged, not replaced."""
    merged = dict(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged
