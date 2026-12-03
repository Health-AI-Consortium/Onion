"""Hierarchical reduce: combine the results of the sites below a bridge into one result.

Runs on the Flare server (``OnionController``), in the nvflare env, so it only uses the
standard library and works on JSON values (nested dicts/lists of numbers, which is
how v6 algorithms return model weights).

A reducer is called as ``fn(results, sites, **kwargs)`` and returns one result, in the
shape the top layer's ``central`` expects from a single ``local``. Built-ins:

- :func:`fedavg`: weighted mean of one key (e.g. model weights) by another (e.g.
  sample size), which is summed.
- :func:`total`: element-wise sum.
- :func:`per_site`: ``{site: result}``.

The envelope names its reducer by reference (``"module:function"``, see
:mod:`onion.reducible` for how users pick one). The server only runs reducers it
allows: the built-ins, plus fnmatch patterns in ``ONION_ALLOWED_REDUCERS``
(comma-separated) for reducers a site admin installed on the server. The envelope
comes from the layer above, so it must not be able to name arbitrary functions.
"""
from __future__ import annotations

import fnmatch
import importlib
import os
from dataclasses import replace
from typing import Any, Callable

from onion.protocol import Envelope

ALLOWED_REDUCERS_ENV = "ONION_ALLOWED_REDUCERS"
BUILTINS = ("fedavg", "total", "per_site")
BUILTIN_REFS = tuple(f"{__name__}:{name}" for name in BUILTINS)
OTHERS = ("per_site", "drop")


# --- element-wise arithmetic on JSON values ------------------------------------

def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _combine(values: list, leaf: Callable[[list], Any], path: str = "") -> Any:
    """Apply ``leaf`` to the numbers at each position of equally-shaped JSON values."""
    first = values[0]
    if isinstance(first, dict):
        keys = set(first)
        if any(not isinstance(v, dict) or set(v) != keys for v in values):
            raise ValueError(f"results differ in shape at {path or 'top level'} (dict keys)")
        return {k: _combine([v[k] for v in values], leaf, f"{path}.{k}") for k in first}
    if isinstance(first, list):
        if any(not isinstance(v, list) or len(v) != len(first) for v in values):
            raise ValueError(f"results differ in shape at {path or 'top level'} (list length)")
        return [_combine([v[i] for v in values], leaf, f"{path}[{i}]") for i in range(len(first))]
    if not all(_is_number(v) for v in values):
        raise TypeError(f"can't reduce non-numeric values at {path or 'top level'}")
    return leaf(values)


def weighted_mean(values: list, weights: list) -> Any:
    total_weight = sum(weights)
    if total_weight <= 0:
        raise ValueError("weights must add up to more than 0")
    return _combine(values, lambda xs: sum(w * x for w, x in zip(weights, xs)) / total_weight)


def elementwise_sum(values: list) -> Any:
    return _combine(values, sum)


def _require_dicts(results: list, keys: list[str]) -> None:
    for i, r in enumerate(results):
        if not isinstance(r, dict):
            raise TypeError(f"result {i} is a {type(r).__name__}, expected a dict")
        missing = [k for k in keys if k not in r]
        if missing:
            raise KeyError(f"result {i} has no {missing}")


def _others(results: list, sites: list, reduced_keys: set, others: str) -> dict:
    """The keys a reducer doesn't combine: ``{key: {site: value}}``, or nothing."""
    if others not in OTHERS:
        raise ValueError(f"others must be one of {OTHERS}, not {others!r}")
    if others == "drop":
        return {}
    keys = [k for k in results[0] if k not in reduced_keys]
    return {k: {site: r.get(k) for site, r in zip(sites, results)} for k in keys}


# --- built-in reducers ------------------------------------------------------------

def fedavg(results: list, sites: list, weights: str = "model_weights", by: str = "sample_size",
           others: str = "per_site") -> dict:
    """``weights``: mean weighted by ``by``; ``by``: summed; other keys per ``others``."""
    _require_dicts(results, [weights, by])
    counts = [r[by] for r in results]
    if not all(_is_number(c) for c in counts):
        raise TypeError(f"{by!r} must be a number in every result")
    return {**_others(results, sites, {weights, by}, others),
            weights: weighted_mean([r[weights] for r in results], counts),
            by: sum(counts)}


def total(results: list, sites: list, keys: list[str] | None = None, others: str = "per_site") -> Any:
    """Element-wise sum of ``keys`` (default: the whole result); other keys per ``others``."""
    if keys is None:
        return elementwise_sum(results)
    _require_dicts(results, keys)
    return {**_others(results, sites, set(keys), others),
            **{k: elementwise_sum([r[k] for r in results]) for k in keys}}


def per_site(results: list, sites: list) -> dict:
    """``{site: result}``: one result for the top layer, nothing combined."""
    return dict(zip(sites, results))


# --- running a reducer --------------------------------------------------------------

def allowed_reducers() -> list[str]:
    extra = os.environ.get(ALLOWED_REDUCERS_ENV, "")
    return [*BUILTIN_REFS, *(p.strip() for p in extra.split(",") if p.strip())]


def resolve(ref: str, allowed: list[str] | None = None) -> Callable:
    """The function ``ref`` ("module:function") names, if this server allows it."""
    allowed = allowed_reducers() if allowed is None else allowed
    if not any(fnmatch.fnmatchcase(ref, pattern) for pattern in allowed):
        raise PermissionError(f"Reducer {ref!r} is not allowed here (see {ALLOWED_REDUCERS_ENV})")
    module, sep, name = ref.partition(":")
    if not sep or not module or not name:
        raise ValueError(f"reducer reference must be 'module:function', not {ref!r}")
    fn = getattr(importlib.import_module(module), name, None)
    if not callable(fn):
        raise ValueError(f"{ref!r} is not a function")
    return fn


def reduce_results(reducer: dict, results: list, sites: list, allowed: list[str] | None = None) -> Any:
    if not results:
        raise ValueError("no results to reduce")
    return resolve(reducer["ref"], allowed)(results, sites, **reducer.get("kwargs", {}))


# runs one sub-round: the envelope (with this sub-round's kwargs) on every site,
# returning (results, sites); raises if any site fails
RoundRunner = Callable[[Envelope, int], "tuple[list, list]"]


def run_sub_rounds(envelope: Envelope, run_round: RoundRunner,
                   allowed: list[str] | None = None) -> tuple[Any, list]:
    """Run ``envelope.sub_rounds`` rounds, reducing after each and feeding the reduced
    result into the next round's kwargs (``envelope.feedback``). Returns the last reduced
    result and the sites of the last round."""
    resolve(envelope.reducer["ref"], allowed)  # fail before any site runs
    kwargs = dict(envelope.kwargs)
    reduced, sites = None, []
    for sub_round in range(envelope.sub_rounds):
        results, sites = run_round(replace(envelope, kwargs=dict(kwargs)), sub_round)
        reduced = reduce_results(envelope.reducer, results, sites, allowed)
        for key, kwarg in envelope.feedback.items():
            if not isinstance(reduced, dict) or key not in reduced:
                raise KeyError(f"feedback: reduced result has no {key!r}")
            kwargs[kwarg] = reduced[key]
    return reduced, sites
