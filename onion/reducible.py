"""Opt-in hierarchical reduce for a v6 function: the user-facing side.

::

    import onion

    @onion.reducible(
        reduce=onion.fedavg(weights="model_weights", by="sample_size"),
        feedback={"model_weights": "model_weights"},  # result key -> kwarg for the next sub-round
        sub_rounds=2,
    )
    @data(1)
    def local(df, config, model_weights=None): ...

The decorator changes nothing about how the function runs. It only records how a
bridge below the top layer should combine its sites' results: on a bridge node the
Onion entrypoint puts that into the envelope (``Mode.REDUCE``), the lower network's
server reduces (:mod:`onion.reduce`), and the top layer gets one result, as if the
whole lower network were one site. Without the decorator a bridge passes every
site's result up (passthrough).

The reducer is a spec, not a function: it runs on the lower network's server, which
has Onion but not the user's package. Use the built-ins (:func:`fedavg`,
:func:`total`, :func:`per_site`) or :func:`reducer` for a function the server's admin
installed and allowed there.
"""
from __future__ import annotations

import functools
from typing import Any, Callable

REDUCE_ATTR = "__onion_reduce__"


def reducer(ref: str, **kwargs: Any) -> dict:
    """A reducer spec: ``ref`` ("module:function") called as ``fn(results, sites, **kwargs)``."""
    module, sep, name = ref.partition(":")
    if not sep or not module or not name:
        raise ValueError(f"reducer reference must be 'module:function', not {ref!r}")
    return {"ref": ref, "kwargs": kwargs}


def fedavg(weights: str = "model_weights", by: str = "sample_size", others: str = "per_site") -> dict:
    """Mean of result key ``weights``, weighted by ``by`` (which is summed).

    Other keys become ``{site: value}`` (``others="per_site"``) or are dropped (``"drop"``).
    """
    return reducer("onion.reduce:fedavg", weights=weights, by=by, others=others)


def total(keys: list[str] | None = None, others: str = "per_site") -> dict:
    """Element-wise sum of ``keys`` (default: the whole result)."""
    return reducer("onion.reduce:total", keys=keys, others=others)


def per_site() -> dict:
    """``{site: result}``: one result for the top layer, nothing combined."""
    return reducer("onion.reduce:per_site")


def reducible(reduce: dict, feedback: dict[str, str] | None = None, sub_rounds: int = 1) -> Callable:
    """Mark a v6 function as reducible below a bridge (see the module docs)."""
    if not isinstance(reduce, dict) or "ref" not in reduce:
        raise TypeError("reduce must be a reducer spec, e.g. onion.fedavg(...)")
    if not isinstance(sub_rounds, int) or sub_rounds < 1:
        raise ValueError("sub_rounds must be a positive integer")
    settings = {"reducer": reduce, "feedback": dict(feedback or {}), "sub_rounds": sub_rounds}

    def decorate(fn: Callable) -> Callable:
        if getattr(fn, "__onion_sub_central__", None) is not None:
            raise TypeError(f"{fn.__name__} already has an onion.sub_central; use one of the two")

        @functools.wraps(fn)  # keeps other decorators' markers, e.g. @algorithm_client's
        def wrapper(*args, **kwargs):
            return fn(*args, **kwargs)

        setattr(wrapper, REDUCE_ATTR, settings)
        return wrapper

    return decorate


def reduce_settings(fn: Any) -> dict | None:
    """The settings :func:`reducible` attached to ``fn``, if any."""
    return getattr(fn, REDUCE_ATTR, None)
