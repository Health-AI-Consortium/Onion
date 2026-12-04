"""Bridge from a vantage6 node to an NVIDIA FLARE network.

The bridge runs a Flare *job script* in a separate nvflare environment (vantage6
4.x and nvflare have conflicting dependencies). Contract for a job script::

    python <job_script> --envelope <envelope.json> --n_clients <n> --output <result.json>

It runs the envelope on the Flare network and writes a JSON-serialisable result to
``--output``. On failure it exits non-zero and may write ``{"error": "..."}`` there.

The default is the generic :mod:`onion.flare.job` (OnionController + OnionExecutor),
which returns one result per site (passthrough). A custom job script can be passed
instead, e.g. ``examples/mnist/flare/bridge_job.py`` (a hand-written FedAvg app).

Two ways to run it:

- :class:`FlareBridge`: what a bridge node does (:mod:`onion.v6.entrypoint`). Runs the
  job script with the nvflare venv that is part of the algorithm image (see
  ``deploy/nvflare-env/``), configured through ``ONION_FLARE_*`` env vars.
- :func:`run_flare_job`: dev shortcut from the repo, using ``.venv-nvf`` through ``uv``.
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterator

from onion.protocol import Envelope

PROJECT_DIR = Path(__file__).resolve().parents[2]  # directory containing pyproject.toml
DEFAULT_NVFLARE_ENV = Path(os.environ.get("ONION_NVFLARE_ENV", PROJECT_DIR / ".venv-nvf"))
# path, not import: this module runs in the vantage6 env, the job script in the nvflare env
DEFAULT_JOB_SCRIPT = Path(__file__).resolve().parents[1] / "flare" / "job.py"
# where deploy/nvflare-env/install.sh puts the nvflare venv in an algorithm image
DEFAULT_IMAGE_NVFLARE_PYTHON = "/opt/onion-nvf/bin/python"


def _nvflare_env(venv: Path) -> dict:
    env = os.environ.copy()
    env["UV_PROJECT_ENVIRONMENT"] = str(venv)
    env.pop("VIRTUAL_ENV", None)  # avoid clashing with the calling (vantage6) venv
    return env


def sync_nvflare_env(venv: Path = DEFAULT_NVFLARE_ENV) -> None:
    """Create/update the nvflare environment from uv.lock."""
    subprocess.run(
        ["uv", "sync", "--frozen", "--group", "nvflare"],
        cwd=PROJECT_DIR, env=_nvflare_env(venv), check=True,
    )


def run_job_script(envelope: Envelope, n_clients: int, python: list[str],
                   job_script: str | Path = DEFAULT_JOB_SCRIPT, extra_args: list[str] | None = None,
                   env: dict | None = None, cwd: str | Path | None = None) -> dict:
    """Run a job script (see the contract above) with ``python`` and return its result.

    ``python`` is the command prefix that runs a Python file in the nvflare env, e.g.
    ``[sys.executable]`` when already in it. Raises ``RuntimeError`` if the script fails.
    """
    if n_clients < 1:
        raise ValueError("n_clients must be at least 1")
    job_script = Path(job_script).resolve()
    if not job_script.is_file():
        raise FileNotFoundError(job_script)

    with tempfile.TemporaryDirectory(prefix="onion-bridge-") as tmp:
        envelope_path = Path(tmp) / "envelope.json"
        output_path = Path(tmp) / "result.json"
        envelope.dump(envelope_path)

        proc = subprocess.run(
            [*python, str(job_script),
             "--envelope", str(envelope_path),
             "--n_clients", str(n_clients),
             "--output", str(output_path),
             *(extra_args or [])],
            cwd=cwd, env=env,
        )
        output = json.loads(output_path.read_text()) if output_path.exists() else None
        if proc.returncode != 0:
            detail = output.get("error") if isinstance(output, dict) else None
            raise RuntimeError(f"Flare job script {job_script.name} failed (exit code {proc.returncode})"
                               + (f": {detail}" if detail else ""))
        if output is None:
            raise RuntimeError(f"Flare job script {job_script} did not write {output_path}")
        return output


def run_flare_job(envelope: Envelope, n_clients: int, job_script: str | Path = DEFAULT_JOB_SCRIPT,
                  venv: Path = DEFAULT_NVFLARE_ENV, sync: bool = True) -> dict:
    """Run ``envelope`` on a Flare network of ``n_clients`` sites and return the job's result.

    Dev shortcut that runs the job script directly from the vantage6 env (via ``uv`` in
    the nvflare venv). On a bridge node, :class:`FlareBridge` runs the same job
    scripts with the image's nvflare venv.
    """
    if sync:
        sync_nvflare_env(venv)
    return run_job_script(envelope, n_clients, python=["uv", "run", "--frozen", "--no-sync", "python"],
                          job_script=job_script, env=_nvflare_env(venv), cwd=PROJECT_DIR)


class FlareBridge:
    """Runs envelopes on a Flare network from a bridge node. Settings (env vars):

    - ``ONION_FLARE_STARTUP_KIT``: Flare admin startup kit; submits to that deployment
      (``--env prod``). Optional ``ONION_FLARE_USERNAME``.
    - ``ONION_FLARE_ENV``: ``prod`` (default if a startup kit is set) or ``sim`` (Flare
      simulator inside the bridge container; dev/tests).
    - ``ONION_FLARE_N_CLIENTS``: number of simulated sites (sim, required), or the
      minimum number of sites (prod, default 1).
    - ``ONION_FLARE_TIMEOUT``: seconds the job waits for the sites (default: forever).
    - ``ONION_NVFLARE_PYTHON``: interpreter of the nvflare venv
      (default ``/opt/onion-nvf/bin/python``).
    - ``ONION_FLARE_JOB_SCRIPT``: a custom job script (default :mod:`onion.flare.job`);
      it only gets the contract's arguments.
    - ``ONION_FLARE_IDLE_TIMEOUT``: for a bridge call with several rounds (:meth:`rounds`),
      seconds the Flare job waits for the next round before ending on its own, in case
      the bridge dies without stopping it (default 600).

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
        self.job_script = getenv("ONION_FLARE_JOB_SCRIPT")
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
        """Options for the default job script (not part of the job script contract)."""
        if self.job_script:
            return []
        args = ["--env", self.env, "--timeout", str(self.timeout)]
        if self.startup_kit:
            args += ["--startup_kit", self.startup_kit]
        if self.username:
            args += ["--username", self.username]
        return args

    def run(self, envelope: Envelope, env: dict | None = None) -> Any:
        """Run ``envelope`` on the Flare network and return the job script's (bridge) result."""
        if not self.configured:
            raise RuntimeError("not a Flare bridge node (set ONION_FLARE_STARTUP_KIT or ONION_FLARE_ENV)")
        return run_job_script(envelope, self.n_clients, python=[self.python],
                              job_script=self.job_script or DEFAULT_JOB_SCRIPT,
                              extra_args=self.job_args(), env=env)

    @contextlib.contextmanager
    def rounds(self) -> Iterator[Callable[[Envelope], Any]]:
        """``run(envelope)`` for several rounds in one bridge call, e.g. a sub-central's.

        With the default job script all rounds share one Flare job (``--serve``, see
        :mod:`onion.flare.serve`), stopped when the block ends; a custom job script runs
        one job per round.
        """
        if not self.configured:
            raise RuntimeError("not a Flare bridge node (set ONION_FLARE_STARTUP_KIT or ONION_FLARE_ENV)")
        if self.job_script:
            yield self.run
            return
        with ServedJobScript([self.python, str(DEFAULT_JOB_SCRIPT)], self.n_clients,
                             [*self.job_args(), "--idle_timeout", str(self.idle_timeout)]) as served:
            yield served.run


class ServedJobScript:
    """The default job script in ``--serve`` mode: one Flare job, one envelope per :meth:`run`."""

    def __init__(self, command: list[str], n_clients: int, extra_args: list[str] | None = None,
                 env: dict | None = None, cwd: str | Path | None = None):
        self._tmp = tempfile.TemporaryDirectory(prefix="onion-bridge-")
        read_fd, write_fd = os.pipe()
        try:
            self.proc = subprocess.Popen(
                [*command, "--serve", "--n_clients", str(n_clients), "--reply_fd", str(write_fd),
                 *(extra_args or [])],
                stdin=subprocess.PIPE, text=True, pass_fds=[write_fd], env=env, cwd=cwd,
            )
        finally:
            os.close(write_fd)
        self.replies = os.fdopen(read_fd)
        self.count = 0

    def run(self, envelope: Envelope) -> Any:
        self.count += 1
        envelope_path = Path(self._tmp.name) / f"envelope-{self.count}.json"
        output_path = Path(self._tmp.name) / f"result-{self.count}.json"
        envelope.dump(envelope_path)
        try:
            self.proc.stdin.write(json.dumps({"envelope": str(envelope_path), "output": str(output_path)}) + "\n")
            self.proc.stdin.flush()
        except BrokenPipeError:
            pass  # reported below
        line = self.replies.readline()
        if not line:
            raise RuntimeError(f"Flare job script ended unexpectedly (exit code {self.proc.wait()})")
        reply = json.loads(line)
        if "error" in reply:
            raise RuntimeError(f"Flare round failed: {reply['error']}")
        return json.loads(output_path.read_text())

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
