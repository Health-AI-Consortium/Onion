"""Sub-central: the user's own orchestration, one layer down.

::

    import onion
    from .central import central

    @onion.sub_central(central, overrides={"config": {"num_rounds": 2}})
    @data(1)
    def local(df, config, model_weights=None): ...

The decorator changes nothing about how ``local`` runs on a regular node. On a bridge
node, the Onion entrypoint runs ``central`` instead, in the bridge container, with the
kwargs the top layer sent to ``local`` (merged with ``overrides``) and a client for the
network below (:class:`onion.v6.sub_central.BridgeClient`): ``client.organization.list()``
gives its sites as organizations 1..n, each ``client.task.create`` is one round on the
sites of the given organizations (through the node's :class:`onion.bridge.Bridge`), and ``client.wait_for_results`` returns one result
per site. Organization ids from the top layer mean nothing below, so override them
(e.g. ``{"config": {"participating_orgs": None}}`` if ``central`` then uses all
organizations). Whatever ``central`` returns is the bridge's result, so it must look
like what ``local`` returns: the top layer sees the whole lower network as one org.

A bridge node has no data, so a function the top layer sends to a bridge org must have
a sub-central; only ``@algorithm_client`` functions without one (e.g. the top layer's
own ``central``) run there as on any node. The sub-central sees every site's result, in the bridge container on
the bridge node; only its return value goes up to the top layer.
"""
from __future__ import annotations

from typing import Any, Callable

SUB_CENTRAL_ATTR = "__onion_sub_central__"


def sub_central(central: Callable, overrides: dict | None = None) -> Callable:
    """Run ``central`` on a bridge node instead of forwarding the decorated function.

    Args:
        central: the orchestrating function, e.g. the package's ``central``; plain
            (``central(client, *args, **kwargs)``) or ``@algorithm_client``.
        overrides: merged into the kwargs on the bridge node (nested dicts are merged),
            e.g. ``{"config": {"num_rounds": 2}}`` for fewer rounds one layer down.
    """
    settings = {"central": central, "overrides": dict(overrides or {})}

    def decorate(fn: Callable) -> Callable:
        setattr(fn, SUB_CENTRAL_ATTR, settings)
        return fn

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
