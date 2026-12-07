"""Running a sub-central on a bridge node (:func:`onion.sub_central`, archive/PLAN.md phase 8).

:class:`BridgeClient` stands in for vantage6's ``AlgorithmClient``: the parts a
``central`` uses to run rounds, mapped onto the network below the bridge. A round runner
(``run_round(envelope) -> bridge result``) does the actual work, e.g.
``FlareBridge.rounds()``, which keeps one Flare job for all rounds of a bridge call.
"""
from __future__ import annotations

import importlib
from typing import Any, Callable

from onion.protocol import Envelope, flatten_results
from onion.sub_central import merge, sub_central_settings

RoundRunner = Callable[[Envelope], Any]

SUPPORTED = "task.create, task.get, wait_for_results and result.from_task"


class _Unsupported:
    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, attr: str):
        raise NotImplementedError(f"client.{self._name}.{attr} is not available to a sub-central on a "
                                  f"bridge node (only {SUPPORTED})")


class BridgeClient:
    """Stand-in ``AlgorithmClient`` for a sub-central on a bridge node.

    - ``task.create(input_, organizations, ...)``: runs ``input_`` (a function of the
      same package) as one round on all sites below the bridge, and blocks until it's
      done. ``organizations`` (top-layer ids) is ignored: the lower network's sites
      take part, whichever they are. Envelopes are made as for the top layer, so a
      :func:`onion.reducible` function is reduced on the lower network's server.
    - ``wait_for_results(task_id)`` / ``result.from_task(task_id)``: one result per
      site (or the reduced result).
    - ``task.get(task_id)``: the task, ``status`` completed.

    Anything else raises ``NotImplementedError``.
    """

    def __init__(self, package: str, run_round: RoundRunner, image: str | None = None):
        self.package = package
        self.image = image
        self.run_round = run_round
        self.tasks: dict[int, dict] = {}
        self.results: dict[int, list] = {}
        self.task = self.Task(self)
        self.result = self.Result(self)

    def wait_for_results(self, task_id: int, interval: float = 1) -> list:
        return self.result.from_task(task_id)

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Unsupported(name)

    class Task:
        def __init__(self, parent: "BridgeClient"):
            self.parent = parent

        def create(self, input_: dict, organizations: list | None = None, name: str = "subtask",
                   description: str = "", **_ignored) -> dict:
            from onion.v6.entrypoint import make_envelope

            if not input_.get("method"):
                raise ValueError("task input without a method")
            task_id = len(self.parent.tasks) + 1
            envelope = make_envelope(input_, self.parent.package, self.parent.image)
            output = self.parent.run_round(envelope)
            self.parent.results[task_id] = flatten_results([output])
            task = {"id": task_id, "name": name, "description": description, "status": "completed"}
            self.parent.tasks[task_id] = task
            return dict(task)

        def get(self, id_: int, **_ignored) -> dict:
            return dict(self.parent.tasks[id_])

        def __getattr__(self, attr: str):
            return getattr(_Unsupported("task"), attr)

    class Result:
        def __init__(self, parent: "BridgeClient"):
            self.parent = parent

        def from_task(self, task_id: int) -> list:
            return list(self.parent.results[task_id])

        def __getattr__(self, attr: str):
            return getattr(_Unsupported("result"), attr)


def sub_central_of(package: str, method: str) -> dict | None:
    """The :func:`onion.sub_central` settings of ``package.method``, if any."""
    return sub_central_settings(getattr(importlib.import_module(package), method, None))


def run_sub_central(package: str, input_data: dict, run_round: RoundRunner, image: str | None = None) -> Any:
    """Run the sub-central of ``input_data["method"]`` with a :class:`BridgeClient`.

    It gets the task's args and kwargs (kwargs merged with the decorator's overrides);
    its return value is the bridge's result.
    """
    settings = sub_central_of(package, input_data["method"])
    if settings is None:
        raise ValueError(f"{package}.{input_data['method']} has no onion.sub_central")
    central = settings["central"]
    args = list(input_data.get("args") or [])
    kwargs = merge(input_data.get("kwargs") or {}, settings["overrides"])
    client = BridgeClient(package, run_round, image)
    if getattr(central, "wrapped_in_algorithm_client_decorator", False):
        return central(*args, mock_client=client, **kwargs)
    return central(client, *args, **kwargs)
