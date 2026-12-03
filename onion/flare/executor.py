"""OnionExecutor: generic Flare client script that runs a v6 function call.

For every task it receives, it takes the :class:`~onion.protocol.Envelope` from
``FLModel.meta``, runs it the way a vantage6 node runs an algorithm, and sends the
result back in ``FLModel.meta``. No per-application Flare code is needed.

"The way a vantage6 node does" means a separate process that calls vantage6's
own ``wrap_algorithm()`` with ``PKG_NAME``, ``INPUT_FILE``, ``OUTPUT_FILE``,
``TOKEN_FILE`` and the database environment variables (``@data`` decorators read
those). This keeps env vars separate per site, lets the algorithm run with an
interpreter that has vantage6 installed (the nvflare env can't), and is the same
interface the docker mode (PLAN.md, phase 5) will use with ``docker run``.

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
from pathlib import Path
from typing import Any

from onion.flare.site import Database, SiteConfig, load_site_config
from onion.protocol import Envelope

# FLModel.meta keys (not to be confused with onion.protocol.RESULT_KEY, which wraps
# a bridge's results for the layer above)
ENVELOPE_META_KEY = "onion_envelope"
RESULT_META_KEY = "onion_result"
ERROR_META_KEY = "onion_error"

WRAP_COMMAND = "from vantage6.algorithm.tools.wrap import wrap_algorithm; wrap_algorithm()"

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


def algorithm_env(site: SiteConfig, package: str, input_file: Path, output_file: Path,
                  token_file: Path) -> dict[str, str]:
    """Environment for the algorithm process, as a vantage6 node would set it."""
    node_env = {
        "INPUT_FILE": str(input_file),
        "OUTPUT_FILE": str(output_file),
        "TOKEN_FILE": str(token_file),
        **_database_env(site.databases),
        **site.env,
    }
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")}
    env.update({k: encode_env_value(v) for k, v in node_env.items()})
    # set by the Dockerfile in a v6 image, and read before decoding: not encoded
    env["PKG_NAME"] = package
    return env


def run_envelope(envelope: Envelope, site: SiteConfig, workdir: str | Path | None = None) -> Any:
    """Run ``envelope`` on this site and return the algorithm's (JSON) result."""
    if not envelope.package:
        raise ValueError("Envelope has no package; running images (docker mode) is not supported yet")
    site.check_allowed(envelope.package)

    with tempfile.TemporaryDirectory(prefix="onion-run-", dir=workdir) as tmp:
        tmp = Path(tmp)
        input_file, output_file, token_file = tmp / "input.json", tmp / "output.json", tmp / "token"
        input_file.write_text(json.dumps(envelope.to_v6_input()))
        token_file.write_text("")  # no vantage6 server behind a Flare site

        proc = subprocess.run(
            [site.python, "-c", WRAP_COMMAND],
            env=algorithm_env(site, envelope.package, input_file, output_file, token_file),
            cwd=tmp,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        sys.stderr.write(proc.stdout)  # algorithm log, ends up in the Flare client log
        if proc.returncode != 0 or not output_file.exists():
            tail = "\n".join(proc.stdout.splitlines()[-20:])
            raise RuntimeError(
                f"{envelope.package}.{envelope.method} failed (exit code {proc.returncode}):\n{tail}"
            )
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
