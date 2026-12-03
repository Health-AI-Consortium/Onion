"""Tiny vantage6 algorithm for testing Onion's plumbing (no ML, runs in milliseconds).

- ``echo``: returns its arguments and some of the environment it ran in.
- ``describe``: a ``@data`` function; returns the shape of the dataframe it got.
"""
import os

from vantage6.algorithm.tools.decorators import data


def echo(**kwargs):
    return {"kwargs": kwargs, "data_path": os.environ.get("DATA_PATH")}


@data(1)
def describe(df):
    return {"rows": int(len(df)), "columns": sorted(df.columns.tolist())}
