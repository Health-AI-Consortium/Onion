"""OnionExecutor without Flare: run envelopes the way a v6 node would.

Run from the repo root (vantage6 env): python -m test.test_executor
"""
import json
import os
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


def python_site(**kwargs) -> SiteConfig:
    """A python-runner site for the example packages."""
    return SiteConfig(**{"runner": "python", "python": sys.executable, "allowed_packages": ["^examples\\."], **kwargs})


def test_echo_and_env():
    # "ABCDEFGH" is valid base32: checks that values are encoded like a v6 node does
    site = python_site(env={"DATA_PATH": "ABCDEFGH"})
    result = run_envelope(Envelope(method="echo", kwargs={"x": [1, 2]}, package="examples.echo"), site)
    assert result == {"kwargs": {"x": [1, 2]}, "data_path": "ABCDEFGH"}, result


def test_data_decorator():
    with tempfile.TemporaryDirectory() as tmp:
        csv = Path(tmp) / "data.csv"
        csv.write_text("a,b\n1,2\n3,4\n5,6\n")
        site = python_site(databases=[Database(label="default", uri=str(csv))])
        result = run_envelope(Envelope(method="describe", package="examples.echo"), site)
    assert result == {"rows": 3, "columns": ["a", "b"]}, result


def test_errors():
    site = python_site(allowed_packages=["examples.mnist"])
    expect(PermissionError, lambda: run_envelope(Envelope(method="echo", package="examples.echo"), site))
    expect(ValueError, lambda: run_envelope(Envelope(method="echo", image="some/image"), site))
    err = expect(RuntimeError, lambda: run_envelope(Envelope(method="nope", package="examples.echo"), python_site()))
    assert "nope" in str(err), err


def test_opt_in():
    """A site runs nothing it didn't allow: docker by default, an allowlist for each runner."""
    assert SiteConfig(allowed_images=[".*"]).runner == "docker"
    e = expect(ValueError, lambda: SiteConfig())  # docker without allowed_images
    assert "allowed_images" in str(e), e
    e = expect(ValueError, lambda: SiteConfig(runner="python"))  # python without allowed_packages
    assert "allowed_packages" in str(e), e
    expect(ValueError, lambda: python_site(allowed_packages=["*"]))  # not a valid regex
    for allowed in ([], ["examples.mnist"], ["^examples\\.m"]):
        expect(PermissionError, lambda: python_site(allowed_packages=allowed).check_allowed("examples.echo"))
    for allowed in ([".*"], ["examples.echo"], ["^examples\\.(echo|mnist)$"]):
        python_site(allowed_packages=allowed).check_allowed("examples.echo")

    old = os.environ.pop("ONION_SITE_CONFIG", None)
    try:
        e = expect(ValueError, lambda: load_site_config("site-1"))  # no config file: nothing runs
        assert "ONION_SITE_CONFIG" in str(e), e
    finally:
        if old is not None:
            os.environ["ONION_SITE_CONFIG"] = old


def test_site_config_file():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sites.json"
        python = {"runner": "python", "allowed_packages": ["examples.mnist"]}
        path.write_text(json.dumps({"sites": {
            "site-1": {**python, "env": {"DATA_PATH": "/d1"}},
            "site-2": {"allowed_images": ["img"], "databases": [{"label": "x", "uri": "/x.csv"}]},
            "site-4": {"env": {}},  # docker (the default) without allowed_images
        }}))
        assert load_site_config("site-1", path).env == {"DATA_PATH": "/d1"}
        site = load_site_config("site-2", path)
        assert site.runner == "docker" and site.databases[0].uri == "/x.csv"
        expect(KeyError, lambda: load_site_config("site-3", path))
        expect(ValueError, lambda: load_site_config("site-4", path))


def test_mnist_local():
    # a partition if they have been made (test/test_data/load_MNIST.py), else the full set
    partition = PARTITIONS / "partition_0"
    env = {"DATA_PATH": str(partition)} if partition.exists() else {}
    site = python_site(env=env)
    envelope = Envelope(method="local", package="examples.mnist",
                        kwargs={"config": {"seed": 7, "max_samples": 500}})
    result = run_envelope(envelope, site)
    assert result["sample_size"] == 500 and "model_weights" in result, result.keys()


if __name__ == "__main__":
    test_echo_and_env()
    test_data_decorator()
    test_errors()
    test_opt_in()
    test_site_config_file()
    test_mnist_local()
    print("executor tests passed")
