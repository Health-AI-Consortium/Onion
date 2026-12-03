"""The v6 entrypoint on regular and bridge nodes, without Flare.

The entrypoint runs as a subprocess, set up the way a vantage6 node starts an algorithm
(``onion.v6.mock.run_as_node``). On the bridge node, a fake job script
(``ONION_FLARE_JOB_SCRIPT``, same contract as the real one) stands in for the Flare
network: it runs the envelope on two pretend sites. The real Flare path is covered by
``test.test_mnist_v6_central_flare``.

Run from the repo root (vantage6 env): python -m test.test_bridge
"""
import base64
import json
import sys
import tempfile
from pathlib import Path

from onion.bridge.flare import FlareBridge
from onion.protocol import RESULT_KEY, wrap_results
from onion.v6.entrypoint import install_flattening, should_forward
from onion.v6.mock import run_as_node

SITES = ["site-1", "site-2"]
IMAGE = "registry.example.org/onion/echo:1"

FAKE_JOB_SCRIPT = '''
import argparse, importlib, json, os, sys
from onion.protocol import Envelope, wrap_results

parser = argparse.ArgumentParser()
for arg in ("--envelope", "--n_clients", "--output"):
    parser.add_argument(arg, required=True)
args = parser.parse_args()  # custom job scripts get the contract's arguments only
envelope = Envelope.load(args.envelope)
with open(os.environ["FAKE_JOB_LOG"], "a") as fp:
    fp.write(json.dumps(envelope.to_dict()) + "\\n")
try:
    fn = getattr(importlib.import_module(envelope.package), envelope.method)
    sites = [f"site-{i + 1}" for i in range(int(args.n_clients))]
    output = wrap_results([fn(*envelope.args, **envelope.kwargs) for _ in sites], sites)
    status = 0
except Exception as e:
    output, status = {"error": f"site-1: {type(e).__name__}: {e}"}, 1
with open(args.output, "w") as fp:
    json.dump(output, fp)
sys.exit(status)
'''


def fake_jwt(claims: dict) -> str:
    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{b64({'alg': 'HS256'})}.{b64(claims)}.signature"


def expect(exc_type, fn):
    try:
        fn()
    except exc_type as e:
        return e
    raise AssertionError(f"expected {exc_type.__name__}")


def test_entrypoint():
    with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
        tmp = Path(tmp)
        job_script, job_log = tmp / "fake_job.py", tmp / "jobs.jsonl"
        job_script.write_text(FAKE_JOB_SCRIPT)
        bridge_env = {
            "ONION_FLARE_ENV": "sim",
            "ONION_FLARE_N_CLIENTS": str(len(SITES)),
            "ONION_FLARE_JOB_SCRIPT": str(job_script),
            "ONION_NVFLARE_PYTHON": sys.executable,  # stands in for the image's nvflare venv
            "FAKE_JOB_LOG": str(job_log),
        }
        token = fake_jwt({"sub": {"type": "container", "task_id": 1, "image": IMAGE}})
        input_ = {"method": "echo", "kwargs": {"weights": [0.5, 1.5]}}

        def jobs():
            lines = job_log.read_text().splitlines() if job_log.exists() else []
            job_log.unlink(missing_ok=True)
            return [json.loads(line) for line in lines]

        # regular node: runs the method itself
        run = run_as_node("examples.echo", input_, token=token)
        assert run.returncode == 0, run.log
        assert run.output == {"kwargs": {"weights": [0.5, 1.5]}, "data_path": None}, run.output

        # bridge node: runs a job on the network below, returns the wrapped per-site results.
        # FAKE_JOB_LOG reaches the job script decoded: the bridge decodes the node's env vars.
        run = run_as_node("examples.echo", input_, bridge_env, token=token)
        assert run.returncode == 0, run.log
        assert run.output[RESULT_KEY]["sites"] == SITES, run.output
        assert run.output[RESULT_KEY]["results"][0]["kwargs"] == {"weights": [0.5, 1.5]}, run.output
        (envelope,) = jobs()
        assert (envelope["package"], envelope["image"], envelope["method"]) == ("examples.echo", IMAGE, "echo")

        # bridge node, ONION_BRIDGE_METHODS excludes the method: runs it itself
        run = run_as_node("examples.echo", input_, {**bridge_env, "ONION_BRIDGE_METHODS": "describe"})
        assert run.returncode == 0 and not jobs() and "kwargs" in run.output, run.log

        # the job fails: the run fails, with the reason in the log (a method that doesn't
        # exist here isn't forwarded by default, so force it)
        run = run_as_node("examples.echo", {"method": "nope"}, {**bridge_env, "ONION_BRIDGE_METHODS": "nope"})
        assert run.returncode != 0 and run.output is None, run.returncode
        assert "site-1" in run.log and "nope" in run.log, run.log

        # misconfigured bridge node (sim without a number of sites): fails, says why
        bad_env = {k: v for k, v in bridge_env.items() if k != "ONION_FLARE_N_CLIENTS"}
        run = run_as_node("examples.echo", input_, bad_env)
        assert run.returncode != 0 and "ONION_FLARE_N_CLIENTS" in run.log, run.log
    print("entrypoint (regular and bridge node): ok", flush=True)


def test_bridge_settings():
    def settings(**env):
        return FlareBridge(env.get)

    assert not settings().configured
    prod = settings(ONION_FLARE_STARTUP_KIT="/kit", ONION_FLARE_USERNAME="bridge@org")
    assert prod.env == "prod" and prod.n_clients == 1
    assert prod.job_args() == ["--env", "prod", "--timeout", "0", "--startup_kit", "/kit", "--username", "bridge@org"]
    sim = settings(ONION_FLARE_ENV="sim", ONION_FLARE_N_CLIENTS="3", ONION_FLARE_TIMEOUT="60")
    assert sim.n_clients == 3 and sim.job_args() == ["--env", "sim", "--timeout", "60"]
    assert settings(ONION_FLARE_ENV="sim", ONION_FLARE_N_CLIENTS="2", ONION_FLARE_JOB_SCRIPT="x.py").job_args() == []
    expect(ValueError, lambda: settings(ONION_FLARE_ENV="prod"))
    expect(ValueError, lambda: settings(ONION_FLARE_ENV="sim"))
    expect(ValueError, lambda: settings(ONION_FLARE_ENV="poc", ONION_FLARE_N_CLIENTS="2"))
    print("bridge settings: ok", flush=True)


def test_should_forward():
    assert should_forward("examples.mnist", "local")
    assert not should_forward("examples.mnist", "central")  # @algorithm_client: orchestrates
    assert not should_forward("examples.mnist", "nonexistent")
    assert should_forward("examples.mnist", "central", methods="central, local")
    assert not should_forward("examples.mnist", "local", methods="partial")
    print("should_forward: ok", flush=True)


def test_flattening():
    from vantage6.algorithm.client import AlgorithmClient

    original = AlgorithmClient.Result.from_task
    AlgorithmClient.Result.from_task = lambda self, task_id: [{"org": 0}, wrap_results([{"s": 1}, {"s": 2}], SITES)]
    try:
        install_flattening()
        install_flattening()  # idempotent
        assert AlgorithmClient.Result.from_task(None, 1) == [{"org": 0}, {"s": 1}, {"s": 2}]
    finally:
        AlgorithmClient.Result.from_task = original
    print("result flattening: ok", flush=True)


if __name__ == "__main__":
    test_entrypoint()
    test_bridge_settings()
    test_should_forward()
    test_flattening()
