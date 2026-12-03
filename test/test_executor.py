"""OnionExecutor without Flare: run envelopes the way a v6 node would.

Run from the repo root (vantage6 env): python -m test.test_executor
"""
import json
import sys
import tempfile
from pathlib import Path

from onion.flare.executor import run_envelope
from onion.flare.site import Database, SiteConfig, load_site_config
from onion.protocol import Envelope

PARTITIONS = Path(__file__).resolve().parent / "test_data" / "MNIST" / "partitions"


def expect(exc_type, fn):
    try:
        fn()
    except exc_type as e:
        return e
    raise AssertionError(f"expected {exc_type.__name__}")


def test_echo_and_env():
    # "ABCDEFGH" is valid base32: checks that values are encoded like a v6 node does
    site = SiteConfig(python=sys.executable, env={"DATA_PATH": "ABCDEFGH"})
    result = run_envelope(Envelope(method="echo", kwargs={"x": [1, 2]}, package="examples.echo"), site)
    assert result == {"kwargs": {"x": [1, 2]}, "data_path": "ABCDEFGH"}, result


def test_data_decorator():
    with tempfile.TemporaryDirectory() as tmp:
        csv = Path(tmp) / "data.csv"
        csv.write_text("a,b\n1,2\n3,4\n5,6\n")
        site = SiteConfig(python=sys.executable, databases=[Database(label="default", uri=str(csv))])
        result = run_envelope(Envelope(method="describe", package="examples.echo"), site)
    assert result == {"rows": 3, "columns": ["a", "b"]}, result


def test_errors():
    site = SiteConfig(python=sys.executable, allowed_packages=["examples.mnist"])
    expect(PermissionError, lambda: run_envelope(Envelope(method="echo", package="examples.echo"), site))
    expect(ValueError, lambda: run_envelope(Envelope(method="echo", image="some/image"), site))
    err = expect(RuntimeError, lambda: run_envelope(
        Envelope(method="nope", package="examples.echo"), SiteConfig(python=sys.executable)))
    assert "nope" in str(err), err


def test_site_config_file():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sites.json"
        path.write_text(json.dumps({"sites": {"site-1": {"env": {"DATA_PATH": "/d1"}},
                                              "site-2": {"databases": [{"label": "x", "uri": "/x.csv"}]}}}))
        assert load_site_config("site-1", path).env == {"DATA_PATH": "/d1"}
        assert load_site_config("site-2", path).databases[0].uri == "/x.csv"
        expect(KeyError, lambda: load_site_config("site-3", path))


def test_mnist_local():
    # a partition if they have been made (test/test_data/load_MNIST.py), else the full set
    partition = PARTITIONS / "partition_0"
    env = {"DATA_PATH": str(partition)} if partition.exists() else {}
    site = SiteConfig(python=sys.executable, env=env)
    envelope = Envelope(method="local", package="examples.mnist",
                        kwargs={"config": {"seed": 7, "max_samples": 500}})
    result = run_envelope(envelope, site)
    assert result["sample_size"] == 500 and "model_weights" in result, result.keys()


if __name__ == "__main__":
    test_echo_and_env()
    test_data_decorator()
    test_errors()
    test_site_config_file()
    test_mnist_local()
    print("executor tests passed")
