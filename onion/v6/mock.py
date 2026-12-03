"""Test helpers around vantage6's MockAlgorithmClient."""
from __future__ import annotations

import json
from typing import Any, Callable

import pandas as pd
from vantage6.algorithm.tools.mock_client import MockAlgorithmClient

from onion.protocol import Envelope, flatten_results

# runs an envelope on the network below a bridge org and returns that org's result
Bridge = Callable[[Envelope], Any]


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
      handed to the bridge, as a bridge node will do (PLAN.md, phase 4).
    - ``wait_for_results`` flattens wrapped bridge results (passthrough mode), as the
      Onion entrypoint will do in the central container.
    """

    def __init__(self, *args, bridges: dict[int, Bridge] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridges = dict(bridges or {})

    def wait_for_results(self, task_id: int, interval: float = 1) -> list:
        return flatten_results(super().wait_for_results(task_id, interval))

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
