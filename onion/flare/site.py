"""Per-site configuration for running v6 algorithms on a Flare client.

A Flare site that joins an Onion network says *how* to run v6 algorithms and
*which data* they get, much like a vantage6 node configuration does. The file is
found through ``ONION_SITE_CONFIG`` and is either a single site config::

    {
      "python": "/path/to/venv/bin/python",      # interpreter with vantage6-algorithm-tools + the algorithm
      "allowed_packages": ["examples.mnist"],      # optional; omitted or null = any package
      "databases": [{"label": "default", "uri": "/data/mnist.csv", "type": "csv"}],
      "env": {"DATA_PATH": "/data/mnist"}          # extra environment variables for the algorithm
    }

or, for a simulation where all sites share one file, ``{"sites": {"site-1": {...}, ...}}``.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

SITE_CONFIG_ENV = "ONION_SITE_CONFIG"


@dataclass
class Database:
    """A database exposed to v6 ``@data`` decorators, as in a vantage6 node config."""

    label: str
    uri: str
    type: str = "csv"
    # optional extras the v6 data loader reads, e.g. {"query": ..., "sheet_name": ...}
    options: dict = field(default_factory=dict)


@dataclass
class SiteConfig:
    python: str = sys.executable
    allowed_packages: list[str] | None = None
    databases: list[Database] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "SiteConfig":
        d = dict(d)
        d["databases"] = [Database(**db) for db in d.get("databases", [])]
        d["env"] = {str(k): str(v) for k, v in d.get("env", {}).items()}
        return cls(**d)

    def check_allowed(self, package: str) -> None:
        if self.allowed_packages is not None and package not in self.allowed_packages:
            raise PermissionError(f"Package {package!r} is not allowed on this site")


def load_site_config(site_name: str, path: str | Path | None = None) -> SiteConfig:
    """Load the config for ``site_name`` from ``path`` (default: $ONION_SITE_CONFIG).

    Without a config file the site runs algorithms with the current interpreter,
    with no databases and no extra environment.
    """
    path = path or os.environ.get(SITE_CONFIG_ENV)
    if not path:
        return SiteConfig()
    data = json.loads(Path(path).read_text())
    if "sites" in data:
        if site_name not in data["sites"]:
            raise KeyError(f"No config for site {site_name!r} in {path}")
        data = data["sites"][site_name]
    return SiteConfig.from_dict(data)
