"""Per-site configuration for running v6 algorithms on a Flare client.

A Flare site that joins an Onion network says *how* to run v6 algorithms and
*which data* they get, much like a vantage6 node configuration does. The file is
found through ``ONION_SITE_CONFIG`` and is either a single site config.

Docker (production: runs the envelope's v6 image unmodified, as a v6 node does)::

    {
      "runner": "docker",
      "allowed_images": ["harbor.example.org/onion/mnist", "^harbor\\.example\\.org/onion/"],  # required
      "databases": [{"label": "default", "uri": "/data/mnist.csv", "type": "csv"}],
      "mounts": {"/data/mnist": "/mnt/mnist"},     # host path -> container path, read-only
      "env": {"DATA_PATH": "/mnt/mnist"},          # extra env vars (container paths)
      "docker": {"network": "none", "pull": "missing", "args": ["--gpus", "all"]}
    }

``allowed_images`` uses the format of a vantage6 node's ``policies.allowed_algorithms``
(:mod:`onion.allowlist`), so entries can be copied from a vantage6 node config: an image
name allows that image (without a tag: any tag or digest of it), and an entry with
regex characters is a regular expression matched at the start of the image. ``[]``
allows nothing, ``[".*"]`` anything.

File databases are mounted read-only at ``/mnt/data/<label>/<file name>``; other URIs
(e.g. a database server) are passed on as they are.

Python (dev/sim: runs the envelope's package with a local interpreter)::

    {
      "runner": "python",                          # the default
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

from onion.allowlist import image_allowed, validate

SITE_CONFIG_ENV = "ONION_SITE_CONFIG"


@dataclass
class Database:
    """A database exposed to v6 ``@data`` decorators, as in a vantage6 node config."""

    label: str
    uri: str
    type: str = "csv"
    # optional extras the v6 data loader reads, e.g. {"query": ..., "sheet_name": ...}
    options: dict = field(default_factory=dict)


RUNNERS = ("python", "docker")
PULL_POLICIES = ("missing", "always", "never")


@dataclass
class DockerSettings:
    binary: str = "docker"
    network: str = "none"  # algorithms get no network unless the site allows it
    pull: str = "missing"  # docker run --pull
    args: list[str] = field(default_factory=list)  # extra `docker run` arguments, e.g. GPUs

    def __post_init__(self):
        if self.pull not in PULL_POLICIES:
            raise ValueError(f"docker.pull must be one of {PULL_POLICIES}, not {self.pull!r}")


@dataclass
class SiteConfig:
    runner: str = "python"
    # python runner
    python: str = sys.executable
    allowed_packages: list[str] | None = None
    # docker runner
    allowed_images: list[str] | None = None
    mounts: dict[str, str] = field(default_factory=dict)
    docker: DockerSettings = field(default_factory=DockerSettings)
    # both
    databases: list[Database] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if self.runner not in RUNNERS:
            raise ValueError(f"runner must be one of {RUNNERS}, not {self.runner!r}")
        if self.runner == "docker" and self.allowed_images is None:
            raise ValueError('runner "docker" needs allowed_images (use [".*"] to allow any image)')
        if self.allowed_images is not None:
            validate(self.allowed_images, "allowed_images")

    @classmethod
    def from_dict(cls, d: dict) -> "SiteConfig":
        d = dict(d)
        d["databases"] = [Database(**db) for db in d.get("databases", [])]
        d["env"] = {str(k): str(v) for k, v in d.get("env", {}).items()}
        d["mounts"] = {str(k): str(v) for k, v in d.get("mounts", {}).items()}
        d["docker"] = DockerSettings(**d.get("docker", {}))
        return cls(**d)

    def check_allowed(self, package: str) -> None:
        if self.allowed_packages is not None and package not in self.allowed_packages:
            raise PermissionError(f"Package {package!r} is not allowed on this site")

    def check_allowed_image(self, image: str) -> None:
        if not image_allowed(image, self.allowed_images or []):
            raise PermissionError(f"Image {image!r} is not allowed on this site")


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
