"""Bridge from a vantage6 node to another vantage6 network (v6 → v6).

A v6 bridge node runs its sub-central's rounds as tasks on a lower vantage6 server, as
a user of that server (``vantage6.client.UserClient``). The lower network's sites are
the organizations of one collaboration there, by name. Each round is one task on the
organizations of that round's sites, with the same image as the bridge's own task;
the lower nodes run it like any other task.

:class:`V6Bridge` is the :class:`~onion.bridge.base.Bridge`: it reads the settings
(``ONION_V6_*``) and logs in at its first round. :class:`V6Network` is its session: it
runs the rounds as tasks with the logged-in client.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable

from onion.bridge.base import Bridge
from onion.protocol import Envelope

PER_PAGE = 100  # items per page when listing from the lower server
LOG_LINES = 20  # lines of a failed run's log in the error


def _ids(value: str | None, name: str) -> list[int] | None:
    if not value:
        return None
    try:
        return [int(part) for part in value.split(",") if part.strip()]
    except ValueError:
        raise ValueError(f"{name} must be comma-separated organization ids, not {value!r}") from None


class V6Bridge(Bridge):
    """The vantage6 network below a bridge node. Logs in once per bridge call, at the
    first round (or :meth:`sites`). Settings (env vars):

    - ``ONION_V6_SERVER_URL``: the lower server, e.g. ``https://v6.example.org``.
      Setting it makes this node a v6 bridge node (:attr:`configured`).
    - ``ONION_V6_SERVER_PORT``, ``ONION_V6_API_PATH``: default ``443``, ``/api``.
    - ``ONION_V6_USERNAME``, ``ONION_V6_PASSWORD``: the bridge's user on the lower
      server (required). It needs to be able to create tasks in the collaboration and
      to see its organizations and runs.
    - ``ONION_V6_COLLABORATION``: the lower collaboration's id (required).
    - ``ONION_V6_ORGANIZATIONS``: comma-separated ids of the organizations of that
      collaboration that are sites below this bridge (default: all of them).
    - ``ONION_V6_DATABASES``: JSON list for the tasks' ``databases``, default
      ``[{"label": "default"}]``.
    - ``ONION_V6_PRIVATE_KEY``: path to the user's organization's private key, if the
      collaboration is encrypted.
    - ``ONION_V6_TIMEOUT``: seconds a round may take before its task is killed and the
      bridge call fails (default: no limit).

    :meth:`from_client` makes one around an already logged-in client instead.
    """

    def __init__(self, getenv: Callable[[str], str | None] = os.environ.get):
        self.server_url = getenv("ONION_V6_SERVER_URL")
        if not self.server_url:
            return  # not a v6 bridge node: nothing else is read
        self.port = getenv("ONION_V6_SERVER_PORT") or "443"
        self.api_path = getenv("ONION_V6_API_PATH") or "/api"
        self.username = getenv("ONION_V6_USERNAME")
        self.password = getenv("ONION_V6_PASSWORD")
        collaboration = getenv("ONION_V6_COLLABORATION")
        self.organizations = _ids(getenv("ONION_V6_ORGANIZATIONS"), "ONION_V6_ORGANIZATIONS")
        databases = getenv("ONION_V6_DATABASES")
        self.private_key = getenv("ONION_V6_PRIVATE_KEY")
        timeout = getenv("ONION_V6_TIMEOUT")

        missing = [name for name, value in (("ONION_V6_USERNAME", self.username),
                                            ("ONION_V6_PASSWORD", self.password),
                                            ("ONION_V6_COLLABORATION", collaboration)) if not value]
        if missing:
            raise ValueError(f"a v6 bridge node (ONION_V6_SERVER_URL set) needs {', '.join(missing)}")
        try:
            self.collaboration = int(collaboration)
        except ValueError:
            raise ValueError(f"ONION_V6_COLLABORATION must be an id, not {collaboration!r}") from None
        self.databases = json.loads(databases) if databases else [{"label": "default"}]
        if not isinstance(self.databases, list):
            raise ValueError("ONION_V6_DATABASES must be a JSON list, e.g. [{\"label\": \"default\"}]")
        self.timeout = float(timeout) if timeout else None

    @property
    def configured(self) -> bool:
        return bool(self.server_url)

    def connect(self):
        """A ``UserClient`` logged in to the lower server, with encryption set up."""
        from vantage6.client import UserClient

        client = UserClient(self.server_url, self.port, self.api_path, log_level="warn")
        client.authenticate(self.username, self.password)
        client.setup_encryption(self.private_key or None)  # also needed without encryption
        return client

    @classmethod
    def from_client(cls, client, collaboration: int, organizations: list[int] | None = None,
                    databases: list[dict] | None = None, timeout: float | None = None) -> "V6Bridge":
        """A bridge whose rounds go through ``client``, an already logged-in ``UserClient``
        (or a stand-in for one), instead of logging in with ``ONION_V6_*`` settings."""
        bridge = cls(lambda name: None)
        bridge._session = V6Network(client, collaboration, organizations, databases, timeout)
        return bridge

    def _open(self) -> "V6Network":
        if not self.configured:
            raise RuntimeError("not a vantage6 bridge node (set ONION_V6_SERVER_URL)")
        return V6Network(self.connect(), self.collaboration, self.organizations, self.databases, self.timeout)

    def _run(self, network: "V6Network", envelope: Envelope) -> dict:
        return network.run(envelope)

    def _sites(self, network: "V6Network") -> list[str]:
        return network.sites()


class V6Network:
    """The organizations of a collaboration on a lower vantage6 server, as the sites
    below a :class:`V6Bridge` (its session); sites are named after the organizations.

    ``client`` is a logged-in ``UserClient`` (:meth:`V6Bridge.connect`). Only its
    ``request`` (raw server responses) and ``_decrypt_field`` are used, plus
    ``task.create`` (which encrypts the input per organization) and ``task.kill``.
    """

    def __init__(self, client, collaboration: int, organizations: list[int] | None = None,
                 databases: list[dict] | None = None, timeout: float | None = None, interval: float = 1):
        self.client = client
        self.collaboration = collaboration
        self.organizations = organizations
        self.databases = databases if databases is not None else [{"label": "default"}]
        self.timeout = timeout
        self.interval = interval
        self._ids: dict[str, int] | None = None  # site name -> organization id

    def _list(self, endpoint: str, **params) -> list[dict]:
        """All items of a paginated list endpoint."""
        items, page = [], 1
        while True:
            response = self.client.request(endpoint, params={**params, "page": page, "per_page": PER_PAGE})
            if not isinstance(response, dict) or "data" not in response:
                raise RuntimeError(f"lower vantage6 server: unexpected response for {endpoint}: {response}")
            items += response["data"]
            if len(response["data"]) < PER_PAGE:
                return items
            page += 1

    def site_ids(self) -> dict[str, int]:
        """Site name -> organization id, for the sites below this bridge."""
        if self._ids is None:
            orgs = self._list("organization", collaboration_id=self.collaboration)
            if self.organizations is not None:
                unknown = sorted(set(self.organizations) - {org["id"] for org in orgs})
                if unknown:
                    raise ValueError(f"organizations {unknown} (ONION_V6_ORGANIZATIONS) are not in collaboration "
                                     f"{self.collaboration} of the lower server")
                orgs = [org for org in orgs if org["id"] in self.organizations]
            if not orgs:
                raise RuntimeError(f"collaboration {self.collaboration} of the lower server has no organizations "
                                   "(or this user can't see them)")
            self._ids = {org["name"]: org["id"] for org in orgs}
        return dict(self._ids)

    def sites(self) -> list[str]:
        return sorted(self.site_ids())

    def run(self, envelope: Envelope) -> dict:
        """One round: a task on the organizations of ``envelope.sites`` (None: all).
        ``{"results": [...], "sites": [...]}``, one result per site, in site-name order."""
        if not envelope.image:
            raise ValueError(f"envelope for {envelope.method} has no image: a vantage6 network can only run images")
        ids = self.site_ids()
        sites = sorted(set(envelope.sites or ids))
        unknown = [site for site in sites if site not in ids]
        if unknown:
            raise ValueError(f"sites {unknown} are not organizations below this bridge (its sites: {sorted(ids)})")

        task = self.client.task.create(
            input_=envelope.to_v6_input(),
            organizations=[ids[site] for site in sites],
            collaboration=self.collaboration,
            image=envelope.image,
            databases=self.databases,
            name=f"onion_{envelope.method}",
            description=f"onion bridge round: {envelope.method} from {envelope.image}",
        )
        if not isinstance(task, dict) or "id" not in task:
            raise RuntimeError(f"lower vantage6 server didn't create the task: {task}")
        self._wait(task["id"])
        return {"results": self._results(task["id"], {ids[site]: site for site in sites}), "sites": sites}

    def _wait(self, task_id: int) -> None:
        from vantage6.common.task_status import has_task_finished

        start, interval = time.monotonic(), self.interval
        while not has_task_finished(self.client.request(f"task/{task_id}/status").get("status")):
            if self.timeout is not None and time.monotonic() - start > self.timeout:
                self.client.task.kill(task_id)
                raise TimeoutError(f"task {task_id} on the lower server took longer than {self.timeout:g} s "
                                   "(ONION_V6_TIMEOUT); killed it")
            time.sleep(interval)
            interval = min(interval * 1.5, 10)

    def _results(self, task_id: int, sites: dict[int, str]) -> list[Any]:
        """The runs' results in site-name order; ``RuntimeError`` if any run failed."""
        runs = self._list("run", task_id=task_id)
        failed = [run for run in runs if run.get("status") != "completed"]
        if failed:
            raise RuntimeError(f"task {task_id} on the lower server failed:\n" + "\n".join(
                f"{sites.get(run['organization']['id'], run['organization']['id'])}: {run.get('status')}\n"
                + "\n".join((run.get("log") or "").splitlines()[-LOG_LINES:]) for run in failed))
        # a run links to its result; a result names its run
        results = self.client._decrypt_field({"data": self._list("result", task_id=task_id)}, "result",
                                             is_single_resource=False)["data"]
        by_run = {(result.get("run") or {}).get("id", result.get("id")): result.get("result") for result in results}
        by_site = {sites[run["organization"]["id"]]: by_run.get(run["id"]) for run in runs}
        missing = sorted(set(sites.values()) - set(by_site))
        if missing:
            raise RuntimeError(f"task {task_id} on the lower server has no run for {missing}")
        return [_deserialize(by_site[site]) for site in sorted(by_site)]


def _deserialize(result: str | bytes | None) -> Any:
    """A run's result, as the algorithm returned it (vantage6 serializes it as JSON)."""
    if result is None or result == "":
        return None
    return json.loads(result)
