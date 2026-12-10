"""OnionExecutor's docker runner: v6 images run unmodified, as a v6 node runs them.

Needs docker. Builds the base image (``Dockerfile``) as ``onion-base:dev``, then
``Dockerfile.example`` on it as ``onion-echo:dev`` (PKG_NAME=examples.echo) and
``onion-mnist:dev`` (cached after the first time); ``--no-build`` skips that.

Run from the repo root (vantage6 env): python -m test.test_docker_executor
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from onion.flare.executor import docker_command, run_envelope
from onion.flare.site import Database, DockerSettings, SiteConfig
from onion.protocol import Envelope

ROOT = Path(__file__).resolve().parents[1]
PARTITIONS = ROOT / "test" / "test_data" / "MNIST" / "partitions"
BASE_IMAGE, ECHO_IMAGE, MNIST_IMAGE = "onion-base:dev", "onion-echo:dev", "onion-mnist:dev"


def build_images():
    def build(*args):
        subprocess.run(["docker", "build", "-q", *args, "."], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)

    build("-t", BASE_IMAGE)
    for image, package in ((MNIST_IMAGE, "examples.mnist"), (ECHO_IMAGE, "examples.echo")):
        build("-f", "Dockerfile.example", "--build-arg", f"ONION_BASE={BASE_IMAGE}",
              "--build-arg", f"PKG_NAME={package}", "-t", image)


def expect(exc_type, fn):
    try:
        fn()
    except exc_type as e:
        return e
    raise AssertionError(f"expected {exc_type.__name__}")


def docker_site(**kwargs) -> SiteConfig:
    return SiteConfig(runner="docker", allowed_images=["onion-mnist", "^onion-echo:dev$"], docker=DockerSettings(pull="never"), **kwargs)


def test_echo_env_and_mounts():
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "hello.txt").write_text("hi")
        # "ABCDEFGH" is valid base32: values must be encoded like a v6 node does
        site = docker_site(env={"DATA_PATH": "/mnt/extra", "OTHER": "ABCDEFGH"}, mounts={tmp: "/mnt/extra"})
        result = run_envelope(Envelope(method="echo", kwargs={"x": [1, 2]}, image=ECHO_IMAGE), site)
    assert result == {"kwargs": {"x": [1, 2]}, "data_path": "/mnt/extra"}, result
    print("docker: echo, env: ok", flush=True)


def test_data_decorator():
    with tempfile.TemporaryDirectory() as tmp:
        csv = Path(tmp) / "data.csv"
        csv.write_text("a,b\n1,2\n3,4\n5,6\n")
        site = docker_site(databases=[Database(label="default", uri=str(csv))])
        result = run_envelope(Envelope(method="describe", image=ECHO_IMAGE), site)
    assert result == {"rows": 3, "columns": ["a", "b"]}, result
    print("docker: @data with a mounted csv database: ok", flush=True)


def test_mnist_local():
    site = docker_site(mounts={str(PARTITIONS / "partition_0"): "/mnt/mnist"}, env={"DATA_PATH": "/mnt/mnist"})
    result = run_envelope(Envelope(method="local", kwargs={"config": {"seed": 7, "max_samples": 300}},
                                   image=MNIST_IMAGE), site)
    assert result["sample_size"] == 300 and "model_weights" in result, sorted(result)
    print(f"docker: mnist local on partition 0: accuracy {result['metrics']['test_accuracy']}", flush=True)


def test_isolation_and_errors():
    site = docker_site()
    cmd = docker_command(Envelope(method="echo", image=ECHO_IMAGE), site, Path("/r"), Path("/e"), {})
    assert cmd[cmd.index("--network") + 1] == "none" and cmd[-1] == ECHO_IMAGE, cmd

    e = expect(PermissionError, lambda: run_envelope(Envelope(method="echo", image="evil/image:dev"), site))
    assert "not allowed" in str(e), e
    expect(ValueError, lambda: run_envelope(Envelope(method="echo", package="examples.echo"), site))
    expect(ValueError, lambda: SiteConfig(runner="docker"))  # no allowlist: refuse
    expect(ValueError, lambda: SiteConfig.from_dict({"runner": "docker", "allowed_images": [".*"],
                                                     "docker": {"pull": "sometimes"}}))
    expect(ValueError, lambda: SiteConfig(runner="docker", allowed_images=["*"]))  # fnmatch-style: not a regex
    e = expect(RuntimeError, lambda: run_envelope(Envelope(method="nope", image=ECHO_IMAGE), site))
    assert "nope" in str(e), e
    print("docker: allowlist, isolation, errors: ok", flush=True)


if __name__ == "__main__":
    if "--no-build" not in sys.argv:
        build_images()
    test_echo_env_and_mounts()
    test_data_decorator()
    test_mnist_local()
    test_isolation_and_errors()
