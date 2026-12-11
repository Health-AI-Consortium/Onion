"""The v6 entrypoint on regular and bridge nodes, without Flare.

The entrypoint runs as a subprocess, set up the way a vantage6 node starts an algorithm
(``onion.v6.mock.run_as_node``). On the bridge node, a fake job script (run by a fake
``ONION_NVFLARE_PYTHON``, same protocol as the real one) stands in for the Flare
network: it runs each envelope on two pretend sites. The real Flare path is covered by
``test.test_mnist_v6_central_flare``. A bridge node runs sub-centrals
(``onion.sub_central``) and plain ``@algorithm_client`` centrals. Also: the stand-in client, and the protocol between bridge and
job script (fake script).

Run from the repo root (vantage6 env): python -m test.test_bridge
"""
import base64
import json
import sys
import tempfile
from pathlib import Path

from onion.bridge import Bridge, bridge_from_env
from onion.bridge.flare import FlareBridge, ServedJobScript
from onion.bridge.v6 import V6Bridge
from onion.protocol import Envelope
from onion.sub_central import merge
from onion.v6.mock import InProcessBridge, run_as_node
from onion.v6.sub_central import BridgeClient, run_sub_central

SITES = ["site-1", "site-2"]
V6_ENV = {"ONION_V6_SERVER_URL": "https://v6", "ONION_V6_USERNAME": "bridge", "ONION_V6_PASSWORD": "pw",
          "ONION_V6_COLLABORATION": "2"}
IMAGE = "registry.example.org/onion/echo:1"

# the job script's side of the bridge protocol (onion.flare.serve), with pretend sites;
# logs every envelope (and its job's pid) to FAKE_JOB_LOG if set
FAKE_SERVE_SCRIPT = '''
import argparse, importlib, json, os, sys
from onion.protocol import Envelope

parser = argparse.ArgumentParser()
parser.add_argument("--n_clients", type=int)
parser.add_argument("--reply_fd", type=int)
args, _ = parser.parse_known_args()
if os.environ.get("FAKE_EXIT"):  # e.g. the Flare job can't start
    sys.exit(int(os.environ["FAKE_EXIT"]))
replies = os.fdopen(args.reply_fd, "w")
sites = [f"site-{i + 1}" for i in range(args.n_clients)]
for line in sys.stdin:
    request = json.loads(line)
    if request.get("sites"):
        replies.write(json.dumps({"ok": True, "sites": sites}) + "\\n")
        replies.flush()
        continue
    envelope = Envelope.from_dict(request["envelope"])
    if os.environ.get("FAKE_JOB_LOG"):
        with open(os.environ["FAKE_JOB_LOG"], "a") as fp:
            fp.write(json.dumps({**envelope.to_dict(), "job": os.getpid()}) + "\\n")
    try:
        fn = getattr(importlib.import_module(envelope.package), envelope.method)
        targets = envelope.sites or sites
        result = {"results": [fn(*envelope.args, **envelope.kwargs) for _ in targets], "sites": targets}
        reply = {"ok": True, "result": result}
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
    return f"{b64({'alg': 'HS256'})}.{b64(claims)}.c2lnbmF0dXJl"  # not verified, but must decode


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

        # bridge node: a method without a sub-central (and not @algorithm_client) fails,
        # before any job starts: a bridge node has no data
        run = run_as_node("examples.echo", input_, bridge_env, token=token)
        assert run.returncode != 0 and run.output is None, run.returncode
        assert "has no @onion.sub_central" in run.log, run.log
        assert jobs() == [], "no job for a method without a sub-central"

        # bridge node: an @algorithm_client method without a sub-central (e.g. the top
        # layer's central) runs as on any node, no job below
        central_env = {**bridge_env, "HOST": "http://v6", "PORT": "5000", "API_PATH": "/api"}
        run = run_as_node("examples.echo", {"method": "echo_central", "kwargs": {"x": 1}}, central_env, token=token)
        assert run.returncode == 0, run.log
        assert run.output == {"central": True, "kwargs": {"x": 1}}, run.output
        assert jobs() == [], "no job for a plain central"

        # sub-central (examples.echo.walk): walk_central runs on the bridge node, its 2 rounds
        # run below in one job; ECHO_N unset: n=1. FAKE_JOB_LOG reaches the job script
        # decoded: the bridge decodes the node's env vars.
        run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": 0}}, bridge_env, token=token)
        assert run.returncode == 0, run.log
        assert run.output == {"value": 2.0, "n": 2, "rounds": 2, "sites": 2}, run.output
        walk_rounds = jobs()
        assert [e["method"] for e in walk_rounds] == ["walk", "walk"], walk_rounds
        assert len({e["job"] for e in walk_rounds}) == 1, walk_rounds  # one job for both rounds
        assert all((e["package"], e["image"], e["sites"]) == ("examples.echo", IMAGE, SITES)
                   for e in walk_rounds), walk_rounds
        assert "sub-central examples.echo.walk_central" in run.log, run.log

        # a subset of the sites: organization 2 is site-2 (ids 1..n in site-name order)
        run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": 0, "org_ids": [2]}}, bridge_env)
        assert run.returncode == 0, run.log
        assert run.output == {"value": 2.0, "n": 1, "rounds": 2, "sites": 1}, run.output
        assert [e["sites"] for e in jobs()] == [["site-2"], ["site-2"]]

        # an organization that isn't a site below: the run fails, before any round
        run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"org_ids": [3]}}, bridge_env)
        assert run.returncode != 0 and "not sites below this bridge" in run.log, run.log
        assert "1=site-1, 2=site-2" in run.log and jobs() == [], run.log

        # a round fails on the sites: the run fails, with the reason in the log
        run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": "x"}}, bridge_env)
        assert run.returncode != 0 and run.output is None, run.returncode
        assert "site-1" in run.log and "TypeError" in run.log, run.log
        jobs()

        # misconfigured bridge node (sim without a number of sites): fails, says why
        bad_env = {k: v for k, v in bridge_env.items() if k != "ONION_FLARE_N_CLIENTS"}
        run = run_as_node("examples.echo", {"method": "walk"}, bad_env)
        assert run.returncode != 0 and "ONION_FLARE_N_CLIENTS" in run.log, run.log

        # configured as both a Flare and a vantage6 bridge: fails, before any job starts
        run = run_as_node("examples.echo", {"method": "walk"}, {**bridge_env, **V6_ENV})
        assert run.returncode != 0 and "both a Flare bridge" in run.log, run.log
        assert jobs() == []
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


def test_flare_bridge_session():
    """One job script per bridge call: started at the first round, stopped at close()."""
    with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
        env = {"ONION_FLARE_ENV": "sim", "ONION_FLARE_N_CLIENTS": str(len(SITES)),
               "ONION_NVFLARE_PYTHON": str(fake_nvflare_python(Path(tmp)))}
        bridge = FlareBridge(env.get)
        assert isinstance(bridge, Bridge) and bridge._session is None  # making one starts nothing
        with bridge:
            assert bridge.sites() == SITES
            served = bridge._session
            for i in (1, 2):
                out = bridge.run(Envelope(method="echo", package="examples.echo", kwargs={"i": i}))
                assert out["sites"] == SITES and out["results"][0]["kwargs"] == {"i": i}, out
            assert bridge._session is served  # same job script for every round
        assert served.proc.returncode == 0  # stopped at the end of the block
        e = expect(RuntimeError, lambda: bridge.sites())
        assert "already ended" in str(e), e

        unused = FlareBridge(env.get)
        unused.close()  # never started: nothing to stop
        expect(RuntimeError, lambda: unused.run(Envelope(method="echo", package="examples.echo")))
    print("Flare bridge session: ok", flush=True)


def test_bridge_selection():
    def bridge(**env):
        return bridge_from_env(env.get)

    assert bridge() is None  # regular node
    assert isinstance(bridge(ONION_FLARE_ENV="sim", ONION_FLARE_N_CLIENTS="2"), FlareBridge)
    assert isinstance(bridge(**V6_ENV), V6Bridge)
    e = expect(ValueError, lambda: bridge(ONION_FLARE_STARTUP_KIT="/kit", **V6_ENV))
    assert "both a Flare bridge" in str(e), e
    expect(ValueError, lambda: bridge(ONION_FLARE_ENV="sim"))  # misconfigured Flare bridge
    print("bridge selection: ok", flush=True)


def test_sub_central():
    network = InProcessBridge(SITES)
    result = run_sub_central("examples.echo", {"method": "walk", "kwargs": {"value": 1, "rounds": 5}}, network)
    assert result["rounds"] == 2 and len(network.envelopes) == 2, result  # overrides win over the top layer's
    assert network.envelopes[0].kwargs == {"value": 1} and network.envelopes[0].package == "examples.echo"
    expect(ValueError, lambda: run_sub_central("examples.echo", {"method": "echo"}, network))  # no sub-central

    # the stand-in client: the sites below as organizations 1..n
    token = fake_jwt({"sub": {"type": "container", "image": IMAGE, "organization_id": 7, "collaboration_id": 3}})
    client = BridgeClient("examples.echo", InProcessBridge(["site-b", "site-a"]), token=token)
    assert client.organization.list() == [{"id": 1, "name": "site-a"}, {"id": 2, "name": "site-b"}]
    assert client.organization.get(2) == {"id": 2, "name": "site-b"}
    assert client.image == IMAGE and client.organization_id == 7  # from the token, as AlgorithmClient does
    task = client.task.create(input_={"method": "echo", "kwargs": {"i": 1}}, organizations=[2])
    assert client.task.get(task["id"])["status"] == "completed"
    assert client.bridge.envelopes[-1].sites == ["site-b"] and client.bridge.envelopes[-1].image == IMAGE
    results = client.wait_for_results(task["id"])
    assert len(results) == 1 and results[0]["kwargs"] == {"i": 1}, results
    assert client.result.from_task(task["id"]) == results
    task = client.task.create(input_={"method": "echo"}, organizations=[2, 1, 2])
    assert client.bridge.envelopes[-1].sites == ["site-a", "site-b"] and len(client.wait_for_results(task["id"])) == 2
    for bad in ([3], [], None):  # not a site below; no organizations
        expect(ValueError, lambda: client.task.create(input_={"method": "echo"}, organizations=bad))
    expect(ValueError, lambda: client.task.create(input_={}, organizations=[1]))  # no method
    expect(ValueError, lambda: client.organization.get(3))
    expect(TypeError, lambda: BridgeClient("examples.echo", object(), token=token))  # not a Bridge

    # anything else is AlgorithmClient's own: it needs the top layer's server
    e = expect(RuntimeError, lambda: client.collaboration.get())
    assert "no vantage6 server" in str(e), e
    from vantage6.algorithm.client import AlgorithmClient
    requests = []
    original = AlgorithmClient.request
    AlgorithmClient.request = lambda self, endpoint, *args, **kwargs: requests.append(endpoint) or {"id": 0}
    try:
        client = BridgeClient("examples.echo", InProcessBridge(SITES), token=token, host="http://v6", port=5000)
        client.collaboration.get()
        client.task.get(99)  # not one of this client's tasks
    finally:
        AlgorithmClient.request = original
    assert requests == ["collaboration/3", "task/99"], requests

    assert merge({"config": {"a": 1, "b": 2}, "x": 1}, {"config": {"b": 3}}) == {"config": {"a": 1, "b": 3}, "x": 1}
    print("sub-central (stand-in client): ok", flush=True)


def test_served_job_script():
    with tempfile.TemporaryDirectory(prefix="onion-test-") as tmp:
        script = Path(tmp) / "fake_serve.py"
        script.write_text(FAKE_SERVE_SCRIPT)
        with ServedJobScript([sys.executable, str(script)], len(SITES)) as served:
            assert served.sites() == SITES
            out = served.run(Envelope(method="echo", package="examples.echo", kwargs={"i": 1}))
            assert out["sites"] == SITES and out["results"][0]["kwargs"] == {"i": 1}
            e = expect(RuntimeError, lambda: served.run(Envelope(method="nope", package="examples.echo")))
            assert "nope" in str(e), e
            out = served.run(Envelope(method="echo", package="examples.echo", kwargs={"i": 2}))  # still serving
            assert out["results"][1]["kwargs"] == {"i": 2}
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


if __name__ == "__main__":
    test_entrypoint()
    test_bridge_settings()
    test_flare_bridge_session()
    test_bridge_selection()
    test_sub_central()
    test_served_job_script()
