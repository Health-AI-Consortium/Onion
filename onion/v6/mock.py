"""Test helpers around vantage6's MockAlgorithmClient, and a fake lower vantage6 server."""
from __future__ import annotations

import contextlib
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pandas as pd
from vantage6.algorithm.tools.mock_client import MockAlgorithmClient

from onion.bridge.base import Bridge as BridgeBase
from onion.flare.executor import encode_env_value
from onion.protocol import Envelope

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


class InProcessBridge(BridgeBase):
    """A pretend bridge (:class:`onion.bridge.Bridge`): runs each round's function in
    this process, once per site, and records the envelopes. Its session is itself, so
    it can't be used after :meth:`close`, like a real bridge."""

    def __init__(self, sites: list[str]):
        self.site_names = sorted(sites)
        self.envelopes: list[Envelope] = []

    def _open(self) -> "InProcessBridge":
        return self

    def _sites(self, session) -> list[str]:
        return list(self.site_names)

    def _run(self, session, envelope: Envelope) -> dict:
        self.envelopes.append(envelope)
        fn = getattr(importlib.import_module(envelope.package), envelope.method)
        sites = envelope.sites or self.site_names
        return {"results": [fn(*envelope.args, **envelope.kwargs) for _ in sites], "sites": list(sites)}


def mock_datasets(num_clients: int) -> list:
    """Empty datasets, purely so the mock client "sees" ``num_clients`` organisations with data.

    Algorithms that load their data themselves (e.g. from DATA_PATH) ignore these.
    """
    return [[{"database": pd.DataFrame(), "db_type": "csv"}] for _ in range(num_clients)]


class MockClient(MockAlgorithmClient):
    """MockAlgorithmClient for Onion tests.

    - ``task.create`` also accepts the UserClient arguments (image, collaboration, ...),
      so it is a drop-in for a ``UserClient`` (e.g. in ``main.py``).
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
                envelope = Envelope.from_v6_input(input_, image=image, package=self.parent.module_name)
                result = bridges[org](envelope)
                self.last_result_id += 1
                self.parent.results.append({
                    "id": self.last_result_id,
                    "result": json.dumps(result),
                    "task": {"id": task["id"]},
                    "organization": {"id": org},
                })
            return task


@contextlib.contextmanager
def _environ(env: dict[str, str]):
    old = {name: os.environ.get(name) for name in env}
    os.environ.update(env)
    try:
        yield
    finally:
        for name, value in old.items():
            os.environ.pop(name) if value is None else os.environ.__setitem__(name, value)


class FakeUserClient:
    """A logged-in vantage6 4.x ``UserClient`` on a pretend lower server, for
    :class:`onion.bridge.v6.V6Network`: one collaboration, the given organizations.

    Responses have the shapes of the real client's: paginated ``{"data": [...]}`` lists;
    runs with ``status``, ``log`` and ``organization``, linking to their result; results
    (JSON text, as the client gives them after decrypting) naming their run. A task runs
    its method in this process when it is created, once per organization, with that
    organization's ``env`` (e.g. its ``DATA_PATH``); an exception makes that run
    ``crashed``, with the traceback as its log. ``stuck``: tasks never finish.
    """

    def __init__(self, package: str, organizations: dict[int, str], collaboration: int = 1,
                 env: dict[int, dict[str, str]] | None = None, stuck: bool = False):
        self.package = package
        self.organizations = dict(organizations)
        self.collaboration = collaboration
        self.env = dict(env or {})
        self.stuck = stuck
        self.tasks: list[dict] = []  # task.create's arguments, plus the task's id
        self.runs: list[dict] = []
        self.results: list[dict] = []
        self.killed: list[int] = []
        self.task = self.Task(self)

    def request(self, endpoint: str, params: dict | None = None, **_ignored) -> dict:
        params = params or {}
        status = re.fullmatch(r"task/(\d+)/status", endpoint)
        if status:
            task_id = int(status.group(1))
            statuses = {run["status"] for run in self.runs if run["task"]["id"] == task_id}
            if task_id in self.killed:
                return {"id": task_id, "status": "killed by user"}
            if self.stuck:
                return {"id": task_id, "status": "active"}
            return {"id": task_id, "status": "completed" if statuses == {"completed"} else "crashed"}
        if endpoint == "organization":
            items = ([{"id": id_, "name": name} for id_, name in sorted(self.organizations.items())]
                     if params.get("collaboration_id") == self.collaboration else [])
        elif endpoint in ("run", "result"):
            items = [item for item in (self.runs if endpoint == "run" else self.results)
                     if item["task"]["id"] == params.get("task_id")]
        else:
            raise NotImplementedError(f"FakeUserClient: {endpoint}")
        page, per_page = params.get("page") or 1, params.get("per_page") or 10
        return {"data": items[(page - 1) * per_page:page * per_page], "links": {}}

    def _decrypt_field(self, data: dict, field: str, is_single_resource: bool) -> dict:
        return data  # an unencrypted collaboration: the client leaves the JSON text as it is

    class Task:
        def __init__(self, parent: "FakeUserClient"):
            self.parent = parent

        def create(self, input_: dict, organizations: list[int], collaboration: int, image: str,
                   name: str = "", description: str = "", databases: list[dict] | None = None, **_ignored) -> dict:
            client = self.parent
            if collaboration != client.collaboration or not organizations or \
                    not set(organizations) <= set(client.organizations):
                return {"msg": f"cannot create a task for organizations {organizations} in collaboration "
                               f"{collaboration}"}  # what the server answers, through the real client
            task_id = len(client.tasks) + 1
            client.tasks.append({"id": task_id, "input_": input_, "organizations": list(organizations),
                                 "collaboration": collaboration, "image": image, "name": name,
                                 "databases": databases})
            fn = getattr(importlib.import_module(client.package), input_["method"])
            for org in organizations:
                run_id = len(client.runs) + 1
                try:
                    with _environ(client.env.get(org, {})):
                        kwargs = dict(input_.get("kwargs") or {})
                        if getattr(fn, "wrapped_in_data_decorator", False):
                            kwargs["mock_data"] = [pd.DataFrame()]
                        result, status, log = fn(*(input_.get("args") or []), **kwargs), "completed", "ok"
                except Exception:
                    result, status, log = None, "crashed", traceback.format_exc()
                task = {"id": task_id, "link": f"/api/task/{task_id}"}
                client.runs.append({"id": run_id, "status": status, "log": log, "task": task,
                                    "organization": {"id": org, "link": f"/api/organization/{org}"},
                                    "results": {"id": run_id, "link": f"/api/result/{run_id}"}})
                client.results.append({"id": run_id, "task": task, "run": {"id": run_id, "link": f"/api/run/{run_id}"},
                                       "result": None if result is None else json.dumps(result)})
            return {"id": task_id, "name": name}

        def kill(self, id_: int) -> dict:
            self.parent.killed.append(id_)
            return {"msg": "killed"}
