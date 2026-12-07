"""The v6 entrypoint on regular and bridge nodes, without Flare.

The entrypoint runs as a subprocess, set up the way a vantage6 node starts an algorithm
(``onion.v6.mock.run_as_node``). On the bridge node, a fake job script (run by a fake
``ONION_NVFLARE_PYTHON``, same protocol as the real one) stands in for the Flare
network: it runs each envelope on two pretend sites. The real Flare path is covered by
``test.test_mnist_v6_central_flare``. Also: sub-centrals (``onion.sub_central``) on a
bridge node, and the protocol between bridge and job script (fake script).

Run from the repo root (vantage6 env): python -m test.test_bridge
"""
import base64
import json
import sys
import tempfile
from pathlib import Path

import onion
from onion.bridge.flare import FlareBridge, ServedJobScript
from onion.protocol import RESULT_KEY, Envelope, wrap_results
from onion.sub_central import merge
from onion.v6.entrypoint import install_flattening
from onion.v6.mock import run_as_node
from onion.v6.sub_central import BridgeClient, run_sub_central

SITES = ["site-1", "site-2"]
IMAGE = "registry.example.org/onion/echo:1"

# the job script's side of the bridge protocol (onion.flare.serve), with pretend sites;
# logs every envelope (and its job's pid) to FAKE_JOB_LOG if set
FAKE_SERVE_SCRIPT = '''
import argparse, importlib, json, os, sys
from onion.protocol import Envelope, wrap_results

parser = argparse.ArgumentParser()
parser.add_argument("--n_clients", type=int)
parser.add_argument("--reply_fd", type=int)
args, _ = parser.parse_known_args()
if os.environ.get("FAKE_EXIT"):  # e.g. the Flare job can't start
    sys.exit(int(os.environ["FAKE_EXIT"]))
replies = os.fdopen(args.reply_fd, "w")
for line in sys.stdin:
    request = json.loads(line)
    envelope = Envelope.load(request["envelope"])
    if os.environ.get("FAKE_JOB_LOG"):
        with open(os.environ["FAKE_JOB_LOG"], "a") as fp:
            fp.write(json.dumps({**envelope.to_dict(), "job": os.getpid()}) + "\\n")
    try:
        fn = getattr(importlib.import_module(envelope.package), envelope.method)
        sites = [f"site-{i + 1}" for i in range(args.n_clients)]
        result = wrap_results([fn(*envelope.args, **envelope.kwargs) for _ in sites], sites)
        open(request["output"], "w").write(json.dumps(result))
        reply = {"ok": True}
    except Exception as e:
        reply = {"error": f"site-1: {type(e).__name__}: {e}"}
    replies.write(json.dumps(reply) + "\\n")
    replies.flush()
'''


def fake_nvflare_python(tmp: Path) -> Path:
    """Stands in for the image's nvflare interpreter: runs the fake serve script instead
    of the job script it is given (``<python> onion/flare/job.py <args>``)."""
    script, python = tmp / "fake_serve.py", tmp / "fake_python"
    script.write_text(FAKE_SERVE_SCRIPT)
    python.write_text(f'#!/bin/sh\nshift\nexec "{sys.executable}" "{script}" "$@"\n')
    python.chmod(0o755)
    return python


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
        job_log = tmp / "jobs.jsonl"
        bridge_env = {
            "ONION_FLARE_ENV": "sim",
            "ONION_FLARE_N_CLIENTS": str(len(SITES)),
            "ONION_NVFLARE_PYTHON": str(fake_nvflare_python(tmp)),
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

        # every method goes to the network below, also an @algorithm_client one
        run = run_as_node("examples.mnist", {"method": "central", "kwargs": {"config": {}}}, bridge_env)
        assert [e["method"] for e in jobs()] == ["central"], run.log

        # the job fails: the run fails, with the reason in the log
        run = run_as_node("examples.echo", {"method": "nope"}, bridge_env)
        assert run.returncode != 0 and run.output is None, run.returncode
        assert "site-1" in run.log and "nope" in run.log, run.log
        jobs()

        # sub-central (examples.echo.walk): walk_central runs on the bridge node, its 2 rounds
        # run below in one job; ECHO_N unset: n=1
        run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": 0}}, bridge_env, token=token)
        assert run.returncode == 0, run.log
        assert run.output == {"value": 2.0, "n": 2, "rounds": 2, "sites": 2}, run.output
        walk_rounds = jobs()
        assert [e["method"] for e in walk_rounds] == ["walk", "walk"], walk_rounds
        assert len({e["job"] for e in walk_rounds}) == 1, walk_rounds  # one job for both rounds
        assert "sub-central examples.echo.walk_central" in run.log, run.log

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
    assert prod.job_args() == ["--env", "prod", "--timeout", "0", "--idle_timeout", "600",
                               "--startup_kit", "/kit", "--username", "bridge@org"]
    sim = settings(ONION_FLARE_ENV="sim", ONION_FLARE_N_CLIENTS="3", ONION_FLARE_TIMEOUT="60",
                   ONION_FLARE_IDLE_TIMEOUT="30")
    assert sim.n_clients == 3 and sim.job_args() == ["--env", "sim", "--timeout", "60", "--idle_timeout", "30"]
    expect(ValueError, lambda: settings(ONION_FLARE_ENV="prod"))
    expect(ValueError, lambda: settings(ONION_FLARE_ENV="sim"))
    expect(ValueError, lambda: settings(ONION_FLARE_ENV="poc", ONION_FLARE_N_CLIENTS="2"))
    print("bridge settings: ok", flush=True)


def test_sub_central():
    sites = ["site-1", "site-2"]
    rounds = []

    def run_round(envelope: Envelope):
        rounds.append(envelope)
        import examples.echo as echo
        return wrap_results([getattr(echo, envelope.method)(**envelope.kwargs) for _ in sites], sites)

    result = run_sub_central("examples.echo", {"method": "walk", "kwargs": {"value": 1, "rounds": 5}}, run_round)
    assert result["rounds"] == 2 and len(rounds) == 2, result  # overrides win over the top layer's kwargs
    assert rounds[0].kwargs == {"value": 1} and rounds[0].package == "examples.echo", rounds[0]

    client = BridgeClient("examples.echo", run_round)
    task = client.task.create(input_={"method": "step"}, organizations=[1, 2])
    (reduced_envelope,) = rounds[-1:]
    assert reduced_envelope.mode is onion.Mode.REDUCE  # a reducible function is reduced below
    assert client.task.get(task["id"])["status"] == "completed"
    assert len(client.wait_for_results(task["id"])) == len(sites)
    expect(NotImplementedError, lambda: client.organization.list())
    expect(NotImplementedError, lambda: client.task.kill(1))
    expect(ValueError, lambda: client.task.create(input_={}))  # no method
    expect(ValueError, lambda: run_sub_central("examples.echo", {"method": "echo"}, run_round))

    expect(TypeError, lambda: onion.reducible(reduce=onion.total())(onion.sub_central(len)(lambda: 0)))
    expect(TypeError, lambda: onion.sub_central(len)(onion.reducible(reduce=onion.total())(lambda: 0)))
    assert merge({"config": {"a": 1, "b": 2}, "x": 1}, {"config": {"b": 3}}) == {"config": {"a": 1, "b": 3}, "x": 1}
    print("sub-central (stand-in client): ok", flush=True)


def test_served_job_script():
    with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
        script = Path(tmp) / "fake_serve.py"
        script.write_text(FAKE_SERVE_SCRIPT)
        with ServedJobScript([sys.executable, str(script)], len(SITES)) as served:
            out = served.run(Envelope(method="echo", package="examples.echo", kwargs={"i": 1}))
            assert out[RESULT_KEY]["sites"] == SITES and out[RESULT_KEY]["results"][0]["kwargs"] == {"i": 1}
            e = expect(RuntimeError, lambda: served.run(Envelope(method="nope", package="examples.echo")))
            assert "nope" in str(e), e
            out = served.run(Envelope(method="echo", package="examples.echo", kwargs={"i": 2}))  # still serving
            assert out[RESULT_KEY]["results"][1]["kwargs"] == {"i": 2}
        assert served.proc.returncode == 0  # ended at EOF

        import os
        os.environ["FAKE_EXIT"] = "3"
        try:
            served = ServedJobScript([sys.executable, str(script)], len(SITES))
        finally:
            del os.environ["FAKE_EXIT"]
        e = expect(RuntimeError, lambda: served.run(Envelope(method="echo", package="examples.echo")))
        assert "exit code 3" in str(e), e
        served.close()
    print("served job script protocol: ok", flush=True)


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
    test_sub_central()
    test_served_job_script()
    test_flattening()
