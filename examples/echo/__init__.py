"""Tiny vantage6 algorithm for testing Onion's plumbing (no ML, runs in milliseconds).

- ``echo``: returns its arguments and some of the environment it ran in.
- ``describe``: a ``@data`` function; returns the shape of the dataframe it got.
- ``step``: reducible (FedAvg of ``value`` by ``n``, fed back for 2 sub-rounds), for
  testing Onion's reduce mode with numbers that are easy to check: a site with
  ``ECHO_N=n`` returns ``{"value": value + n, "n": n}``.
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
