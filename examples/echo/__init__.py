"""Tiny vantage6 algorithm for testing Onion's plumbing (no ML, runs in milliseconds).

- ``echo``: returns its arguments and some of the environment it ran in.
- ``describe``: a ``@data`` function; returns the shape of the dataframe it got.
- ``walk``: has a sub-central (``walk_central``, a plain function: weighted mean of
  ``value`` by ``n`` over ``rounds`` rounds, on the organizations ``org_ids``, default
  all), which runs on a bridge node; for testing
  Onion's sub-centrals with numbers that are easy to check: a site with ``ECHO_N=n``
  returns ``{"value": value + n, "n": n}``. Its result also says how many rounds ran
  on how many sites. A non-numeric ``value`` makes the sites fail.
- ``echo_central``: an ``@algorithm_client`` function (like a top-level ``central``)
  that only echoes its arguments; it runs as-is on regular and bridge nodes.
"""
import os

from vantage6.algorithm.tools.decorators import algorithm_client, data

import onion


def echo(**kwargs):
    return {"kwargs": kwargs, "data_path": os.environ.get("DATA_PATH")}


@algorithm_client
def echo_central(client, **kwargs):
    return {"central": True, "kwargs": kwargs}


@data(1)
def describe(df):
    return {"rows": int(len(df)), "columns": sorted(df.columns.tolist())}


def walk_central(client, value: float = 0, rounds: int = 1, org_ids: list | None = None):
    """Sub-central of ``walk``: ``rounds`` rounds, each a weighted mean of the sites' ``value``."""
    org_ids = org_ids or [org["id"] for org in client.organization.list()]
    sites = None
    for _ in range(rounds):
        task = client.task.create(input_={"method": "walk", "kwargs": {"value": value}}, organizations=org_ids)
        results = client.wait_for_results(task["id"])
        n = sum(r["n"] for r in results)
        value = sum(r["value"] * r["n"] for r in results) / n
        sites = len(results)
    return {"value": value, "n": n, "rounds": rounds, "sites": sites}


@onion.sub_central(walk_central, overrides={"rounds": 2})
def walk(value: float = 0, rounds: int = 1, org_ids: list | None = None):
    n = int(os.environ.get("ECHO_N", 1))
    return {"value": value + n, "n": n, "data_path": os.environ.get("DATA_PATH")}
