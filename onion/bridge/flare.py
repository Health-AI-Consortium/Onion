"""Bridge from a vantage6 node to an NVIDIA FLARE network.

The bridge runs Onion's Flare job script (:mod:`onion.flare.job`) in a separate nvflare
environment (vantage6 4.x and nvflare have conflicting dependencies). One bridge call
is one Flare job, which runs one or more envelopes (rounds) as the bridge sends them::

    <nvflare python> onion/flare/job.py --n_clients <n> --reply_fd <fd> [--env ... --timeout ...]

Requests are JSON lines on its stdin: ``{"envelope": <file>, "output": <file>}`` (one
round) or ``{"sites": true}``. Replies are JSON lines on ``--reply_fd``: ``{"ok": true}``
(the round's result is in the output file), ``{"ok": true, "sites": [...]}``, or
``{"error": "..."}`` (that request failed; the job keeps serving). At EOF on stdin the
job is stopped and the script exits (see :mod:`onion.flare.serve`).

:class:`FlareBridge` is what a bridge node uses (:mod:`onion.v6.entrypoint`), a
:class:`~onion.bridge.base.Bridge`. At its first round it starts the job script with the
nvflare venv that is part of the algorithm image (built from the ``nvflare`` dependency
group, see the ``Dockerfile``); :class:`ServedJobScript` talks to that script. It is
configured through ``ONION_FLARE_*`` env vars.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from onion.bridge.base import Bridge
from onion.protocol import Envelope

# path, not import: this module runs in the vantage6 env, the job script in the nvflare env
JOB_SCRIPT = Path(__file__).resolve().parents[1] / "flare" / "job.py"
# where the Dockerfile puts the nvflare venv in an algorithm image
DEFAULT_IMAGE_NVFLARE_PYTHON = "/opt/onion-nvf/bin/python"


class FlareBridge(Bridge):
    """The Flare network below a bridge node. One Flare job per bridge call: it starts
    at the first round (or :meth:`sites`) and is stopped at :meth:`close`. Settings
    (env vars):

    - ``ONION_FLARE_STARTUP_KIT``: Flare admin startup kit; submits to that deployment
      (``--env prod``). Optional ``ONION_FLARE_USERNAME``.
    - ``ONION_FLARE_ENV``: ``prod`` (default if a startup kit is set) or ``sim`` (Flare
      simulator inside the bridge container; dev/tests).
    - ``ONION_FLARE_N_CLIENTS``: number of simulated sites (sim, required), or the
      minimum number of sites (prod, default 1).
    - ``ONION_FLARE_TIMEOUT``: seconds the job waits for the sites (default: forever).
    - ``ONION_NVFLARE_PYTHON``: interpreter of the nvflare venv
      (default ``/opt/onion-nvf/bin/python``).
    - ``ONION_FLARE_IDLE_TIMEOUT``: seconds the Flare job waits for the bridge's next
      round before ending on its own, in case the bridge dies without stopping it
      (default 600).

    A node is a Flare bridge node if ``ONION_FLARE_STARTUP_KIT`` or ``ONION_FLARE_ENV``
    is set (:meth:`configured`).
    """

    def __init__(self, getenv: Callable[[str], str | None] = os.environ.get):
        self.startup_kit = getenv("ONION_FLARE_STARTUP_KIT")
        self.username = getenv("ONION_FLARE_USERNAME")
        self.env = getenv("ONION_FLARE_ENV") or ("prod" if self.startup_kit else None)
        n_clients = getenv("ONION_FLARE_N_CLIENTS")
        timeout = getenv("ONION_FLARE_TIMEOUT")
        self.python = getenv("ONION_NVFLARE_PYTHON") or DEFAULT_IMAGE_NVFLARE_PYTHON
        idle_timeout = getenv("ONION_FLARE_IDLE_TIMEOUT")

        if self.env not in (None, "sim", "prod"):
            raise ValueError(f"ONION_FLARE_ENV must be 'sim' or 'prod', not {self.env!r}")
        if self.env == "prod" and not self.startup_kit:
            raise ValueError("ONION_FLARE_ENV=prod needs ONION_FLARE_STARTUP_KIT")
        if self.env == "sim" and not n_clients:
            raise ValueError("ONION_FLARE_ENV=sim needs ONION_FLARE_N_CLIENTS")
        self.n_clients = int(n_clients) if n_clients else 1
        self.timeout = int(timeout) if timeout else 0
        self.idle_timeout = int(idle_timeout) if idle_timeout else 600

    @property
    def configured(self) -> bool:
        return self.env is not None

    def job_args(self) -> list[str]:
        """Options for the job script."""
        args = ["--env", self.env, "--timeout", str(self.timeout), "--idle_timeout", str(self.idle_timeout)]
        if self.startup_kit:
            args += ["--startup_kit", self.startup_kit]
        if self.username:
            args += ["--username", self.username]
        return args

    def _open(self) -> "ServedJobScript":
        if not self.configured:
            raise RuntimeError("not a Flare bridge node (set ONION_FLARE_STARTUP_KIT or ONION_FLARE_ENV)")
        return ServedJobScript([self.python, str(JOB_SCRIPT)], self.n_clients, self.job_args())

    def _run(self, served: "ServedJobScript", envelope: Envelope) -> dict:
        return served.run(envelope)

    def _sites(self, served: "ServedJobScript") -> list[str]:
        return served.sites()

    def _close(self, served: "ServedJobScript") -> None:
        served.close()


class ServedJobScript:
    """A running job script (see the module docs): one Flare job, one envelope per
    :meth:`run`. The session of a :class:`FlareBridge`."""

    def __init__(self, command: list[str], n_clients: int, extra_args: list[str] | None = None,
                 env: dict | None = None, cwd: str | Path | None = None):
        self._tmp = tempfile.TemporaryDirectory(prefix="onion-bridge-")
        read_fd, write_fd = os.pipe()
        try:
            self.proc = subprocess.Popen(
                [*command, "--n_clients", str(n_clients), "--reply_fd", str(write_fd),
                 *(extra_args or [])],
                stdin=subprocess.PIPE, text=True, pass_fds=[write_fd], env=env, cwd=cwd,
            )
        finally:
            os.close(write_fd)
        self.replies = os.fdopen(read_fd)
        self.count = 0
        self._sites: list[str] | None = None

    def _request(self, request: dict) -> dict:
        try:
            self.proc.stdin.write(json.dumps(request) + "\n")
            self.proc.stdin.flush()
        except BrokenPipeError:
            pass  # reported below
        line = self.replies.readline()
        if not line:
            raise RuntimeError(f"Flare job script ended unexpectedly (exit code {self.proc.wait()})")
        return json.loads(line)

    def run(self, envelope: Envelope) -> Any:
        """Run one round; ``{"results": [...], "sites": [...]}``, one result per site."""
        self.count += 1
        envelope_path = Path(self._tmp.name) / f"envelope-{self.count}.json"
        output_path = Path(self._tmp.name) / f"result-{self.count}.json"
        envelope.dump(envelope_path)
        reply = self._request({"envelope": str(envelope_path), "output": str(output_path)})
        if "error" in reply:
            raise RuntimeError(f"Flare round failed: {reply['error']}")
        return json.loads(output_path.read_text())

    def sites(self) -> list[str]:
        """The names of the job's sites, sorted (starts the job if it hasn't started yet)."""
        if self._sites is None:
            reply = self._request({"sites": True})
            if "error" in reply:
                raise RuntimeError(f"Flare job: {reply['error']}")
            self._sites = list(reply["sites"])
        return list(self._sites)

    def close(self, timeout: float = 300) -> None:
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.replies.close()
        self._tmp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
