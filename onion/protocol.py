"""Wire format between layers.

An :class:`Envelope` is what a bridge node sends to the network below it: one v6-style
function call ("run ``method(*args, **kwargs)`` from ``package`` / ``image`` on these
sites below me"), i.e. one round of a sub-central (:func:`onion.sub_central`). It
carries nothing about the top layer's central logic.

The network below answers each envelope with one result per site, which only the
sub-central sees; whatever the sub-central returns is the bridge's result for the top
layer, an ordinary v6 result.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

# 3: sub-central only (mode, reducer, feedback and sub_rounds are gone); sites added
PROTOCOL_VERSION = 3


@dataclass
class Envelope:
    method: str
    kwargs: dict = field(default_factory=dict)
    args: list = field(default_factory=list)
    # how to find the code: a docker image (prod) and/or an importable package (sim/dev)
    image: str | None = None
    package: str | None = None
    # names of the sites to run on; None: all sites of the network below
    sites: list[str] | None = None
    version: int = PROTOCOL_VERSION

    def __post_init__(self):
        if self.sites is not None and (not isinstance(self.sites, list) or not self.sites):
            raise ValueError("sites must be a non-empty list of site names, or None for all sites")

    # --- (de)serialisation ---------------------------------------------------
    def to_dict(self) -> dict:
        return asdict(self)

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
                      package: str | None = None, sites: list[str] | None = None) -> "Envelope":
        """Build an envelope from a vantage6 task input (``{"method", "args", "kwargs"}``)."""
        if "method" not in input_:
            raise ValueError("vantage6 task input has no 'method'")
        return cls(
            method=input_["method"],
            args=list(input_.get("args", [])),
            kwargs=dict(input_.get("kwargs", {})),
            image=image,
            package=package,
            sites=sites,
        )

    def to_v6_input(self) -> dict:
        """The vantage6 task input that runs this envelope's function call."""
        return {"method": self.method, "args": list(self.args), "kwargs": dict(self.kwargs)}
