"""Bridge from a vantage6 node to an NVIDIA FLARE network.

The bridge runs a Flare *job script* in a separate nvflare environment (vantage6
4.x and nvflare have conflicting dependencies). Contract for a job script::

    python <job_script> --envelope <envelope.json> --n_clients <n> --output <result.json>

It runs the envelope on the Flare network and writes a JSON-serialisable result to
``--output``. On failure it exits non-zero and may write ``{"error": "..."}`` there.

The default is the generic :mod:`onion.flare.job` (OnionController + OnionExecutor),
which returns one result per site (passthrough). A custom job script can be passed
instead, e.g. ``examples/mnist/flare/bridge_job.py`` (a hand-written FedAvg app).

Dev/sim only: in production this moves to a separate bridge agent (PLAN.md, phase 4).
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from onion.protocol import Envelope

PROJECT_DIR = Path(__file__).resolve().parents[2]  # directory containing pyproject.toml
DEFAULT_NVFLARE_ENV = Path(os.environ.get("ONION_NVFLARE_ENV", PROJECT_DIR / ".venv-nvf"))
# path, not import: this module runs in the vantage6 env, the job script in the nvflare env
DEFAULT_JOB_SCRIPT = Path(__file__).resolve().parents[1] / "flare" / "job.py"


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


def run_flare_job(envelope: Envelope, n_clients: int, job_script: str | Path = DEFAULT_JOB_SCRIPT,
                  venv: Path = DEFAULT_NVFLARE_ENV, sync: bool = True) -> dict:
    """Run ``envelope`` on a Flare network of ``n_clients`` sites and return the job's result."""
    if n_clients < 1:
        raise ValueError("n_clients must be at least 1")
    job_script = Path(job_script).resolve()
    if not job_script.is_file():
        raise FileNotFoundError(job_script)

    if sync:
        sync_nvflare_env(venv)

    with tempfile.TemporaryDirectory(prefix="onion-bridge-") as tmp:
        envelope_path = Path(tmp) / "envelope.json"
        output_path = Path(tmp) / "result.json"
        envelope.dump(envelope_path)

        proc = subprocess.run(
            [
                "uv", "run", "--frozen", "--no-sync",
                "python", str(job_script),
                "--envelope", str(envelope_path),
                "--n_clients", str(n_clients),
                "--output", str(output_path),
            ],
            cwd=PROJECT_DIR, env=_nvflare_env(venv),
        )
        output = json.loads(output_path.read_text()) if output_path.exists() else None
        if proc.returncode != 0:
            detail = output.get("error") if isinstance(output, dict) else None
            raise RuntimeError(f"Flare job script {job_script.name} failed (exit code {proc.returncode})"
                               + (f": {detail}" if detail else ""))
        if output is None:
            raise RuntimeError(f"Flare job script {job_script} did not write {output_path}")
        return output
