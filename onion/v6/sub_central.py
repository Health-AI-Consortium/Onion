"""Running a sub-central on a bridge node (:func:`onion.sub_central`).

:class:`BridgeClient` is vantage6's ``AlgorithmClient`` with the calls a ``central`` uses
to run rounds mapped onto the network below the bridge: its ``task.create`` runs one
round with the node's :class:`~onion.bridge.base.Bridge` (e.g. ``FlareBridge``, which
keeps one Flare job for all rounds of a bridge call).
"""
from __future__ import annotations

import base64
import importlib
import json
import os
from typing import Any

from vantage6.algorithm.client import AlgorithmClient

from onion.bridge.base import Bridge
from onion.protocol import Envelope
from onion.sub_central import merge, sub_central_settings


def placeholder_token() -> str:
    """An unsigned container token with an empty identity, for a client without a node."""
    def b64(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{b64({'alg': 'HS256', 'typ': 'JWT'})}.{b64({'sub': {}})}.none"


class BridgeClient(AlgorithmClient):
    """``AlgorithmClient`` for a sub-central on a bridge node.

    The sites of the network below are pseudo-organizations, with ids 1..n in sorted
    site-name order (stable within a bridge call):

    - ``organization.list()`` / ``organization.get(id)``: those sites, ``{"id", "name"}``.
    - ``task.create(input_, organizations, ...)``: runs ``input_`` (a function of the
      same package) as one round on the sites with those ids (``bridge.run``), and
      blocks until it's done.
    - ``wait_for_results(task_id)`` / ``result.from_task(task_id)``: one result per
      site, in site-name order.
    - ``task.get(task_id)``: the task, ``status`` completed.

    Everything else is ``AlgorithmClient``'s own: it goes to the vantage6 server with
    the bridge container's token, so it describes the **top** layer (its
    collaboration, its organizations and runs). Its ids can collide with the
    pseudo-organizations' and the tasks' here. Without a server (``host`` None, e.g.
    in tests) such calls raise ``RuntimeError``.
    """

    def __init__(self, package: str, bridge: Bridge, image: str | None = None, token: str | None = None,
                 host: str | None = None, port: int | str | None = None, path: str = "/api"):
        if not isinstance(bridge, Bridge):
            raise TypeError(f"bridge must be an onion.bridge.Bridge, not {type(bridge).__name__}")
        super().__init__(token or placeholder_token(), host, port, path)
        self.package = package
        self.bridge = bridge
        self.image = image or self.image  # the image the rounds run (default: the token's)
        self.has_server = host is not None
        self.tasks: dict[int, dict] = {}
        self.results: dict[int, list] = {}
        self._sites: list[str] | None = None

    @classmethod
    def from_env(cls, package: str, bridge: Bridge, image: str | None = None) -> "BridgeClient":
        """With the token and server of the container (``TOKEN_FILE``, ``HOST``, ``PORT``,
        ``API_PATH``, as ``@algorithm_client`` reads them), where available."""
        token = None
        token_file = os.environ.get("TOKEN_FILE")
        if token_file and os.path.exists(token_file):
            with open(token_file) as fp:
                token = fp.read().strip() or None
        return cls(package, bridge, image, token=token, host=os.environ.get("HOST"),
                   port=os.environ.get("PORT"), path=os.environ.get("API_PATH", "/api"))

    def request(self, *args, **kwargs) -> dict:
        if not self.has_server:
            endpoint = args[0] if args else kwargs.get("endpoint")
            raise RuntimeError(f"no vantage6 server for this request ({endpoint}): only task.create, "
                               "task.get, wait_for_results, result.from_task and organization.list/get "
                               "work without one")
        return super().request(*args, **kwargs)

    def wait_for_results(self, task_id: int, interval: float = 1) -> list:
        return self.result.from_task(task_id)

    # --- the sites below the bridge as pseudo-organizations ---------------------------------

    def sites(self) -> list[str]:
        if self._sites is None:
            self._sites = sorted(self.bridge.sites())
        return list(self._sites)

    def site_organizations(self) -> list[dict]:
        return [{"id": i + 1, "name": site} for i, site in enumerate(self.sites())]

    def sites_of(self, organizations: list[int] | None) -> list[str]:
        """The site names for organization ids, in site-name order."""
        orgs = {org["id"]: org["name"] for org in self.site_organizations()}
        if not organizations:
            raise ValueError("task.create needs the organizations to run on "
                             f"(the sites below this bridge: {self._describe(orgs)})")
        unknown = [org for org in organizations if org not in orgs]
        if unknown:
            raise ValueError(f"organizations {unknown} are not sites below this bridge "
                             f"(its sites: {self._describe(orgs)})")
        return sorted({orgs[org] for org in organizations})

    @staticmethod
    def _describe(orgs: dict) -> str:
        return ", ".join(f"{id_}={name}" for id_, name in orgs.items())

    class Task(AlgorithmClient.Task):
        def create(self, input_: dict, organizations: list[int] = None, name: str = "subtask",
                   description: str = None) -> dict:
            client = self.parent
            if not input_.get("method"):
                raise ValueError("task input without a method")
            sites = client.sites_of(organizations)
            envelope = Envelope.from_v6_input(input_, image=client.image, package=client.package, sites=sites)
            task_id = len(client.tasks) + 1
            client.results[task_id] = list(client.bridge.run(envelope)["results"])
            task = {"id": task_id, "name": name, "description": description or "", "status": "completed",
                    "organizations": [org for org in client.site_organizations() if org["name"] in sites]}
            client.tasks[task_id] = task
            return dict(task)

        def get(self, task_id: int) -> dict:
            if task_id in self.parent.tasks:
                return dict(self.parent.tasks[task_id])
            return super().get(task_id)

    class Result(AlgorithmClient.Result):
        def from_task(self, task_id: int) -> list:
            if task_id in self.parent.results:
                return list(self.parent.results[task_id])
            return super().from_task(task_id)

    class Organization(AlgorithmClient.Organization):
        def list(self) -> list[dict]:
            return self.parent.site_organizations()

        def get(self, id_: int) -> dict:
            for org in self.parent.site_organizations():
                if org["id"] == id_:
                    return dict(org)
            raise ValueError(f"organization {id_} is not a site below this bridge")


def sub_central_of(package: str, method: str) -> dict:
    """The :func:`onion.sub_central` settings of ``package.method`` (``ValueError`` if none)."""
    settings = sub_central_settings(getattr(importlib.import_module(package), method, None))
    if settings is None:
        raise ValueError(f"{package}.{method} has no @onion.sub_central; on a bridge node, "
                         "which has no data, only sub-centrals and @algorithm_client functions run (mark the function the top layer sends to this org, e.g. "
                         "local, with @onion.sub_central(central))")
    return settings


def run_sub_central(package: str, input_data: dict, bridge: Bridge, image: str | None = None,
                    client: BridgeClient | None = None) -> Any:
    """Run the sub-central of ``input_data["method"]`` with a :class:`BridgeClient` on ``bridge``.

    It gets the task's args and kwargs (kwargs merged with the decorator's overrides);
    its return value is the bridge's result. The client is made from the container's
    env (:meth:`BridgeClient.from_env`) unless one is given; without ``image``, the
    rounds run the image of the container's token.
    """
    from vantage6.algorithm.tools.util import info

    method = input_data.get("method")
    if not method:
        raise ValueError("task input has no method")
    settings = sub_central_of(package, method)
    central = settings["central"]
    info(f"onion bridge: running {package}.{method}'s sub-central "
         f"{central.__module__}.{central.__qualname__} here, its rounds on the network below")
    args = list(input_data.get("args") or [])
    kwargs = merge(input_data.get("kwargs") or {}, settings["overrides"])
    client = client or BridgeClient.from_env(package, bridge, image)
    if getattr(central, "wrapped_in_algorithm_client_decorator", False):
        return central(*args, mock_client=client, **kwargs)
    return central(client, *args, **kwargs)
