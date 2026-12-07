"""Test helpers around vantage6's MockAlgorithmClient."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pandas as pd
from vantage6.algorithm.tools.mock_client import MockAlgorithmClient

from onion.flare.executor import encode_env_value
from onion.protocol import Envelope
from onion.v6.entrypoint import make_envelope

# runs an envelope on the network below a bridge org and returns that org's result
Bridge = Callable[[Envelope], Any]


@dataclass
class NodeRun:
    returncode: int
    output: Any  # the run's result (None if no output file was written)
    log: str


def run_as_node(package: str, input_: dict, node_env: dict[str, str] | None = None,
                token: str = "", python: str = sys.executable) -> NodeRun:
    """Run ``python -m onion.v6.entrypoint`` the way a vantage6 node starts an algorithm.

    Input/output/token files, ``node_env`` and the file locations are base32-encoded like
    a node encodes them; ``PKG_NAME`` is plain (it comes from the image's Dockerfile).
    """
    with tempfile.TemporaryDirectory(prefix="onion-node-") as tmp:
        tmp = Path(tmp)
        (tmp / "input.json").write_text(json.dumps(input_))
        (tmp / "token").write_text(token)
        output = tmp / "output.json"
        encoded = {"INPUT_FILE": str(tmp / "input.json"), "OUTPUT_FILE": str(output),
                   "TOKEN_FILE": str(tmp / "token"), **(node_env or {})}
        env = {k: v for k, v in os.environ.items() if not k.startswith("ONION_")}
        env.update({k: encode_env_value(v) for k, v in encoded.items()})
        env["PKG_NAME"] = package
        proc = subprocess.run([python, "-m", "onion.v6.entrypoint"], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        result = json.loads(output.read_text()) if output.exists() else None
    return NodeRun(proc.returncode, result, proc.stdout)


def node_bridge(node_env: dict[str, str]) -> Bridge:
    """A :data:`Bridge` that runs the entrypoint as a bridge node configured with ``node_env``."""
    def bridge(envelope: Envelope) -> Any:
        run = run_as_node(envelope.package, envelope.to_v6_input(), node_env)
        sys.stderr.write(run.log)
        if run.returncode != 0:
            tail = "\n".join(run.log.splitlines()[-20:])
            raise RuntimeError(f"bridge node failed (exit code {run.returncode}):\n{tail}")
        return run.output
    return bridge


class InProcessNetwork:
    """A pretend lower network (:class:`onion.v6.sub_central.LowerNetwork`): runs each
    round's function in this process, once per site, and records the envelopes."""

    def __init__(self, sites: list[str]):
        self._sites = sorted(sites)
        self.envelopes: list[Envelope] = []

    def sites(self) -> list[str]:
        return list(self._sites)

    def run(self, envelope: Envelope) -> dict:
        import importlib

        self.envelopes.append(envelope)
        fn = getattr(importlib.import_module(envelope.package), envelope.method)
        sites = envelope.sites or self._sites
        return {"results": [fn(*envelope.args, **envelope.kwargs) for _ in sites], "sites": list(sites)}


def mock_datasets(num_clients: int) -> list:
    """Empty datasets, purely so the mock client "sees" ``num_clients`` organisations with data.

    Algorithms that load their data themselves (e.g. from DATA_PATH) ignore these.
    """
    return [[{"database": pd.DataFrame(), "db_type": "csv"}] for _ in range(num_clients)]


class MockClient(MockAlgorithmClient):
    """MockAlgorithmClient for Onion tests.

    - ``task.create`` also accepts the UserClient arguments (image, collaboration, ...),
      so it is a drop-in for a ``UserClient`` (e.g. in ``main.py`` or
      :func:`onion.bridge.v6.run_on_v6`).
    - ``bridges`` maps organisation ids to a :data:`Bridge`. Tasks for those orgs don't
      run the method locally; the task input is turned into an :class:`Envelope` and
      handed to the bridge, as :mod:`onion.v6.entrypoint` does on a bridge node (every
      method); its return value is that org's result. Use :func:`node_bridge` to run
      the real entrypoint as a bridge node.
    """

    def __init__(self, *args, bridges: dict[int, Bridge] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridges = dict(bridges or {})

    class Task(MockAlgorithmClient.Task):
        def create(self, input_: dict, organizations: list, collaboration: int = None,
                   image: str = None, name: str = "mock", description: str = "mock", **_ignored):
            bridges = self.parent.bridges
            regular = [org for org in organizations if org not in bridges]
            bridged = [org for org in organizations if org in bridges]

            if regular or not bridged:
                task = super().create(input_=input_, organizations=regular,
                                      name=name, description=description)
            else:
                task = {"id": len(self.parent.tasks) + 1, "name": name, "description": description}
                self.parent.tasks.append(task)

            for org in bridged:
                envelope = make_envelope(input_, self.parent.module_name, image)
                result = bridges[org](envelope)
                self.last_result_id += 1
                self.parent.results.append({
                    "id": self.last_result_id,
                    "result": json.dumps(result),
                    "task": {"id": task["id"]},
                    "organization": {"id": org},
                })
            return task
