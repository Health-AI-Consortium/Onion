"""OnionExecutor: generic Flare client script that runs a v6 function call.

For every task it receives, it takes the :class:`~onion.protocol.Envelope` from
``FLModel.meta``, runs it the way a vantage6 node runs an algorithm, and sends the
result back in ``FLModel.meta``. No per-application Flare code is needed.

"The way a vantage6 node does" means: ``INPUT_FILE``, ``OUTPUT_FILE``, ``TOKEN_FILE``
and the database env vars (``@data`` decorators read those), base32-encoded like a
node encodes them, for one of two runners (``runner`` in the site config,
:mod:`onion.flare.site`):

- ``docker`` (the default; production): ``docker run`` of the envelope's image,
  **unmodified**, with its own entrypoint (``wrap_algorithm()`` or the Onion
  entrypoint). The image must be allowed by the site's ``allowed_images`` (vantage6
  node format, :mod:`onion.allowlist`); the run gets no network by default, the run
  files under ``/mnt/onion`` and the site's data mounted read-only.
- ``python`` (dev/sim): a subprocess calling vantage6's ``wrap_algorithm()`` with the
  envelope's package (``PKG_NAME``) and the site's interpreter (the nvflare env can't
  have vantage6). The package must be allowed by the site's ``allowed_packages``.

A site without a (valid) site config runs nothing: every round gets its error.

Use as a Flare ``ScriptRunner`` script: ``python -m onion.flare.executor`` (or the
path of this file). Nothing in this module imports nvflare at import time, so
:func:`run_envelope` can be used and tested without Flare.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

from onion.flare.site import Database, SiteConfig, load_site_config
from onion.protocol import Envelope

# FLModel.meta keys
ENVELOPE_META_KEY = "onion_envelope"
RESULT_META_KEY = "onion_result"
ERROR_META_KEY = "onion_error"

WRAP_COMMAND = "from vantage6.algorithm.tools.wrap import wrap_algorithm; wrap_algorithm()"

# where the docker runner mounts things inside the algorithm container
CONTAINER_RUN_DIR = "/mnt/onion"
CONTAINER_DATA_DIR = "/mnt/data"

# vantage6 nodes base32-encode the env vars they pass to algorithms, and the
# algorithm tools decode them (vantage6.common.globals: STRING_ENCODING,
# ENV_VAR_EQUALS_REPLACEMENT). Encode ours the same way, so values that happen to
# be valid base32 are not decoded by mistake.
_ENV_EQUALS_REPLACEMENT = "!"


def encode_env_value(value: str) -> str:
    return base64.b32encode(value.encode("utf-8")).decode("utf-8").replace("=", _ENV_EQUALS_REPLACEMENT)


def _database_env(databases: list[Database]) -> dict[str, str]:
    env = {}
    if databases:
        env["USER_REQUESTED_DATABASE_LABELS"] = ",".join(db.label for db in databases)
    for db in databases:
        prefix = db.label.upper()
        env[f"{prefix}_DATABASE_URI"] = db.uri
        env[f"{prefix}_DATABASE_TYPE"] = db.type
        for key, value in db.options.items():
            env[f"{prefix}_{key.upper()}"] = str(value)
    return env


def node_env(site: SiteConfig, databases: list[Database], input_file: str, output_file: str,
             token_file: str) -> dict[str, str]:
    """The (unencoded) env vars a vantage6 node gives an algorithm, plus the site's extras."""
    return {
        "INPUT_FILE": input_file,
        "OUTPUT_FILE": output_file,
        "TOKEN_FILE": token_file,
        **_database_env(databases),
        **site.env,
    }


def algorithm_env(site: SiteConfig, package: str, input_file: Path, output_file: Path,
                  token_file: Path) -> dict[str, str]:
    """Environment for the algorithm process (python runner), as a vantage6 node would set it."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")}
    env.update({k: encode_env_value(v) for k, v in
                node_env(site, site.databases, str(input_file), str(output_file), str(token_file)).items()})
    # set by the Dockerfile in a v6 image, and read before decoding: not encoded
    env["PKG_NAME"] = package
    return env


def container_databases(databases: list[Database]) -> tuple[list[Database], dict[str, str]]:
    """Databases as the container sees them, and the read-only mounts they need.

    A URI that is an existing host path (file or directory) is mounted at
    ``/mnt/data/<label>/<name>``; anything else (e.g. a database server) is kept.
    """
    seen, result, mounts = set(), [], {}
    for db in databases:
        if db.label in seen:
            raise ValueError(f"duplicate database label {db.label!r}")
        seen.add(db.label)
        host = Path(db.uri)
        if host.is_absolute() and host.exists():
            target = f"{CONTAINER_DATA_DIR}/{db.label}/{host.name}"
            mounts[str(host.resolve())] = target
            db = Database(label=db.label, uri=target, type=db.type, options=db.options)
        result.append(db)
    return result, mounts


def docker_command(envelope: Envelope, site: SiteConfig, run_dir: Path, env_file: Path,
                   mounts: dict[str, str]) -> list[str]:
    """``docker run`` for one algorithm run: the image's own entrypoint, nothing else."""
    cmd = [site.docker.binary, "run", "--rm",
           "--name", f"onion-{uuid.uuid4().hex[:12]}",
           "--label", "onion.run=1",
           "--network", site.docker.network,
           "--pull", site.docker.pull,
           "--env-file", str(env_file),  # not on the command line: values (URIs) stay out of `ps`
           "-v", f"{run_dir}:{CONTAINER_RUN_DIR}"]
    for host, container in {**mounts, **site.mounts}.items():
        cmd += ["-v", f"{Path(host).resolve()}:{container}:ro"]
    return cmd + [*site.docker.args, envelope.image]


def _run_python(envelope: Envelope, site: SiteConfig, run_dir: Path) -> subprocess.CompletedProcess:
    if not envelope.package:
        raise ValueError("Envelope has no package; this site's python runner needs one")
    site.check_allowed(envelope.package)
    env = algorithm_env(site, envelope.package, run_dir / "input.json", run_dir / "output.json",
                        run_dir / "token")
    return subprocess.run([site.python, "-c", WRAP_COMMAND], env=env, cwd=run_dir,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _run_docker(envelope: Envelope, site: SiteConfig, run_dir: Path) -> subprocess.CompletedProcess:
    if not envelope.image:
        raise ValueError("Envelope has no image; this site's docker runner needs one")
    site.check_allowed_image(envelope.image)
    databases, mounts = container_databases(site.databases)
    env = node_env(site, databases, f"{CONTAINER_RUN_DIR}/input.json",
                   f"{CONTAINER_RUN_DIR}/output.json", f"{CONTAINER_RUN_DIR}/token")
    env_file = run_dir.parent / "algorithm.env"  # outside the mounted run dir
    env_file.write_text("".join(f"{k}={encode_env_value(v)}\n" for k, v in env.items()))
    # the image may run as any user: it must be able to write its output. Other local
    # users still can't get in: run_dir sits inside a TemporaryDirectory, which is 0o700
    # and owned by the Flare client user. The docker daemon (root) does the bind mount.
    run_dir.chmod(0o733)
    return subprocess.run(docker_command(envelope, site, run_dir, env_file, mounts),
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def run_envelope(envelope: Envelope, site: SiteConfig, workdir: str | Path | None = None) -> Any:
    """Run ``envelope`` on this site and return the algorithm's (JSON) result."""
    runner = _run_docker if site.runner == "docker" else _run_python
    with tempfile.TemporaryDirectory(prefix="onion-run-", dir=workdir) as tmp:
        run_dir = Path(tmp) / "run"
        run_dir.mkdir()
        (run_dir / "input.json").write_text(json.dumps(envelope.to_v6_input()))
        (run_dir / "token").write_text("")  # no vantage6 server behind a Flare site

        proc = runner(envelope, site, run_dir)
        sys.stderr.write(proc.stdout)  # algorithm log, ends up in the Flare client log
        output_file = run_dir / "output.json"
        if proc.returncode != 0 or not output_file.exists():
            tail = "\n".join(proc.stdout.splitlines()[-20:])
            what = (f"{envelope.method} in image {envelope.image}" if site.runner == "docker"
                    else f"{envelope.package}.{envelope.method}")
            raise RuntimeError(f"{what} failed (exit code {proc.returncode}):\n{tail}")
        return json.loads(output_file.read_text())


def main() -> None:
    import nvflare.client as flare

    flare.init()
    site_name = flare.get_site_name()
    try:
        site, site_error = load_site_config(site_name), None
    except Exception as e:  # keep the site up, so the server gets the error instead of a crash
        site, site_error = None, f"invalid site config for {site_name}: {type(e).__name__}: {e}"

    while flare.is_running():
        task = flare.receive()
        meta = {}
        try:
            if site_error:
                raise RuntimeError(site_error)
            envelope = Envelope.from_dict(task.meta[ENVELOPE_META_KEY])
            meta[RESULT_META_KEY] = run_envelope(envelope, site)
        except Exception as e:  # report to the server instead of crashing the site
            meta[ERROR_META_KEY] = f"{type(e).__name__}: {e}"
        flare.send(flare.FLModel(params={}, meta=meta))


if __name__ == "__main__":
    main()
