"""Tiny vantage6 algorithm for testing Onion's plumbing (no ML, runs in milliseconds).

- ``echo``: returns its arguments and some of the environment it ran in.
- ``describe``: a ``@data`` function; returns the shape of the dataframe it got.
- ``step``: reducible (FedAvg of ``value`` by ``n``, fed back for 2 sub-rounds), for
  testing Onion's reduce mode with numbers that are easy to check: a site with
  ``ECHO_N=n`` returns ``{"value": value + n, "n": n}``.
- ``walk``: the same as ``step``, but with a sub-central (``walk_central``, a plain
  function: weighted mean of ``value`` by ``n`` over ``rounds`` rounds), which runs on
  a bridge node; for testing Onion's sub-central mode. Its result also says how many
  rounds ran on how many sites.
"""
import os

from vantage6.algorithm.tools.decorators import data

import onion


def echo(**kwargs):
    return {"kwargs": kwargs, "data_path": os.environ.get("DATA_PATH")}


@data(1)
def describe(df):
    return {"rows": int(len(df)), "columns": sorted(df.columns.tolist())}


@onion.reducible(reduce=onion.fedavg(weights="value", by="n"), feedback={"value": "value"}, sub_rounds=2)
def step(value: float = 0):
    n = int(os.environ.get("ECHO_N", 1))
    return {"value": value + n, "n": n, "data_path": os.environ.get("DATA_PATH")}


def walk_central(client, value: float = 0, rounds: int = 1):
    """Sub-central of ``walk``: ``rounds`` rounds, each a weighted mean of the sites' ``value``."""
    sites = None
    for _ in range(rounds):
        task = client.task.create(input_={"method": "walk", "kwargs": {"value": value}}, organizations=[])
        results = client.wait_for_results(task["id"])
        n = sum(r["n"] for r in results)
        value = sum(r["value"] * r["n"] for r in results) / n
        sites = len(results)
    return {"value": value, "n": n, "rounds": rounds, "sites": sites}


@onion.sub_central(walk_central, overrides={"rounds": 2})
def walk(value: float = 0, rounds: int = 1):
    n = int(os.environ.get("ECHO_N", 1))
    return {"value": value + n, "n": n, "data_path": os.environ.get("DATA_PATH")}
