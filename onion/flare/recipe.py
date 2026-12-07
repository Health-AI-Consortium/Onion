"""OnionRecipe: the generic Flare job that runs Onion envelopes on all sites."""
from __future__ import annotations

from nvflare.fuel.utils.constants import FrameworkType
from nvflare.job_config.api import FedJob
from nvflare.job_config.script_runner import ScriptRunner
from nvflare.recipe.spec import Recipe

import onion.flare.executor
from onion.flare.controller import OnionController


class OnionRecipe(Recipe):
    """``OnionController`` on the server, ``OnionExecutor`` on every client.

    The job runs envelopes as they arrive (app commands, or files in ``inbox``) until
    stopped or ``idle_timeout`` seconds without any (see :mod:`onion.flare.controller`
    and :mod:`onion.flare.serve`). Sites find their configuration through
    ``ONION_SITE_CONFIG`` (see :mod:`onion.flare.site`).
    """

    def __init__(self, min_clients: int, timeout: int = 0, name: str = "onion", idle_timeout: int = 600,
                 inbox: str | None = None):
        job = FedJob(name=name, min_clients=min_clients)
        job.to_server(OnionController(timeout=timeout, idle_timeout=idle_timeout, inbox=inbox))
        job.to_clients(ScriptRunner(script=onion.flare.executor.__file__, framework=FrameworkType.RAW))
        super().__init__(job)

