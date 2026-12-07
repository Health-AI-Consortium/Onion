"""Wire format between layers.

An :class:`Envelope` is what travels from a top-layer task to a bridge, and from
the bridge to the lower-layer platform. It carries everything needed to run one
v6-style function call ("run ``method(*args, **kwargs)`` from ``package`` /
``image`` on every site below me") and nothing about the top layer's central
logic.

Bridge results travel back up wrapped by :func:`wrap_results`, so that the top
layer can recognise and flatten them (see archive/PLAN.md, passthrough mode).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

# 2: reducer is a spec ({"ref", "kwargs"}), feedback added (phase 6)
PROTOCOL_VERSION = 2

# key under which a bridge result is wrapped
RESULT_KEY = "__onion__"


class Mode(str, Enum):
    """How the bridge combines the results of the sites below it."""

    PASSTHROUGH = "passthrough"  # return one result per site
    REDUCE = "reduce"  # aggregate into a single result with ``reducer``, possibly over sub-rounds


@dataclass
class Envelope:
    method: str
    kwargs: dict = field(default_factory=dict)
    args: list = field(default_factory=list)
    # how to find the code: a docker image (prod) and/or an importable package (sim/dev)
    image: str | None = None
    package: str | None = None
    mode: Mode = Mode.PASSTHROUGH
    # REDUCE mode only (see onion.reduce):
    # {"ref": "module:function", "kwargs": {...}}, called as fn(results, sites, **kwargs)
    reducer: dict | None = None
    # result key -> kwarg: what the reduced result feeds into the next sub-round
    feedback: dict = field(default_factory=dict)
    sub_rounds: int = 1
    version: int = PROTOCOL_VERSION

    def __post_init__(self):
        self.mode = Mode(self.mode)
        if self.sub_rounds < 1:
            raise ValueError("sub_rounds must be at least 1")
        if self.mode is Mode.REDUCE:
            if not isinstance(self.reducer, dict) or not isinstance(self.reducer.get("ref"), str):
                raise ValueError('REDUCE mode requires a reducer {"ref": "module:function", "kwargs": {...}}')
            if set(self.reducer) - {"ref", "kwargs"}:
                raise ValueError(f"Unknown reducer fields: {sorted(set(self.reducer) - {'ref', 'kwargs'})}")
        elif self.reducer or self.feedback or self.sub_rounds != 1:
            raise ValueError("reducer, feedback and sub_rounds > 1 need REDUCE mode")

    # --- (de)serialisation ---------------------------------------------------
    def to_dict(self) -> dict:
        d = asdict(self)
        d["mode"] = self.mode.value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Envelope":
        version = d.get("version", PROTOCOL_VERSION)
        if version != PROTOCOL_VERSION:
            raise ValueError(
                f"Unsupported onion protocol version {version} (expected {PROTOCOL_VERSION})"
            )
        known = cls.__dataclass_fields__.keys()
        unknown = set(d) - set(known)
        if unknown:
            raise ValueError(f"Unknown envelope fields: {sorted(unknown)}")
        return cls(**d)

    def dump(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict()))

    @classmethod
    def load(cls, path: str | Path) -> "Envelope":
        return cls.from_dict(json.loads(Path(path).read_text()))

    # --- vantage6 interop ----------------------------------------------------
    @classmethod
    def from_v6_input(cls, input_: dict, image: str | None = None,
                      package: str | None = None, **kwargs: Any) -> "Envelope":
        """Build an envelope from a vantage6 task input (``{"method", "args", "kwargs"}``)."""
        if "method" not in input_:
            raise ValueError("vantage6 task input has no 'method'")
        return cls(
            method=input_["method"],
            args=list(input_.get("args", [])),
            kwargs=dict(input_.get("kwargs", {})),
            image=image,
            package=package,
            **kwargs,
        )

    def to_v6_input(self) -> dict:
        """The vantage6 task input that runs this envelope's function call."""
        return {"method": self.method, "args": list(self.args), "kwargs": dict(self.kwargs)}


# --- bridge results ----------------------------------------------------------

def wrap_results(results: list, sites: list | None = None) -> dict:
    """Wrap the per-site results of a bridge so the layer above can recognise them."""
    if sites is not None and len(sites) != len(results):
        raise ValueError("sites and results must have the same length")
    return {RESULT_KEY: {"version": PROTOCOL_VERSION, "results": list(results), "sites": sites}}


def is_bridge_result(result: Any) -> bool:
    return isinstance(result, dict) and RESULT_KEY in result


def flatten_results(results: list) -> list:
    """Replace every wrapped bridge result by the per-site results it contains."""
    flat = []
    for result in results:
        if is_bridge_result(result):
            flat.extend(result[RESULT_KEY]["results"])
        else:
            flat.append(result)
    return flat
