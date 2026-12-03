"""OnionRecipe: the generic Flare job that runs one envelope on all sites."""
from __future__ import annotations

import json
from pathlib import Path

from nvflare.fuel.utils.constants import FrameworkType
from nvflare.job_config.api import FedJob
from nvflare.job_config.script_runner import ScriptRunner
from nvflare.recipe.spec import Recipe

import onion.flare.executor
from onion.flare.controller import OUTPUT_FILE, OnionController


class OnionRecipe(Recipe):
    """``OnionController`` on the server, ``OnionExecutor`` on every client.

    Run it like any recipe, e.g. ``OnionRecipe(...).execute(SimEnv(num_clients=2))``,
    and read the outcome from the result with :func:`read_output`. Sites find their
    configuration through ``ONION_SITE_CONFIG`` (see :mod:`onion.flare.site`).
    """

    def __init__(self, envelope_path: str | Path, min_clients: int, timeout: int = 0,
                 name: str = "onion"):
        envelope_path = Path(envelope_path).resolve()
        job = FedJob(name=name, min_clients=min_clients)
        job.to_server(OnionController(envelope_file=envelope_path.name, timeout=timeout))
        job.to_server(str(envelope_path))  # shipped into the server app's custom dir
        job.to_clients(ScriptRunner(script=onion.flare.executor.__file__, framework=FrameworkType.RAW))
        super().__init__(job)


def read_output(result_dir: str | Path) -> dict:
    """The controller's output (``{"results", "sites", "errors"}``) from a job result directory."""
    matches = sorted(Path(result_dir).rglob(OUTPUT_FILE))
    if not matches:
        raise FileNotFoundError(f"No {OUTPUT_FILE} in {result_dir}; did the server workflow run?")
    return json.loads(matches[0].read_text())
