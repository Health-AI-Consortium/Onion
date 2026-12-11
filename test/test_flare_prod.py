"""The bridge on a real, local Flare deployment (POC mode) instead of the simulator.

Starts its own Flare POC deployment (server + 2 clients as local processes, in a temp
workspace; ports 8002/8003 must be free), and stops it at the end. The bridge runs in
prod mode (``ProdEnv``) with the POC admin startup kit, i.e. the same path as a real
deployment: one Flare job per bridge call.

- A sub-central through the real entrypoint as bridge node: its rounds run in one
  served Flare job (app commands), which the bridge stops at the end. Also a round
  that fails on the sites.
- The full chain (mocked top-level v6 → the real entrypoint as bridge node → POC):
  a 3-round MNIST central with a sub-central; one Flare job per top-level round.

Run from the repo root (vantage6 env): python -m test.test_flare_prod   (~5 min)
"""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from onion.v6.mock import node_bridge, run_as_node
from test.mnist_chain import BRIDGE_ORG, MAX_SAMPLES, PARTITIONS, run_central

ROOT = Path(__file__).resolve().parents[1]
NVFLARE_ENV = Path(os.environ.get("ONION_NVFLARE_ENV", ROOT / ".venv-nvf"))
NVFLARE_PYTHON = NVFLARE_ENV / "bin" / "python"
SITES = ["site-1", "site-2"]
ADMIN = "admin@nvidia.com"

LIST_JOBS = """
import json, sys
from nvflare.fuel.flare_api.flare_api import new_secure_session
sess = new_secure_session(sys.argv[1], sys.argv[2])
try:
    print(json.dumps(sess.list_jobs(), default=str))
finally:
    sess.close()
"""


class Poc:
    """A local Flare POC deployment in ``workspace``."""

    def __init__(self, workspace: Path, site_config: Path):
        self.workspace = workspace
        self.env = {**os.environ, "NVFLARE_POC_WORKSPACE": str(workspace), "ONION_SITE_CONFIG": str(site_config)}
        self.admin_kit = workspace / "example_project" / "prod_00" / ADMIN

    def nvflare(self, *args):
        subprocess.run([str(NVFLARE_ENV / "bin" / "nvflare"), "poc", *args], env=self.env, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, timeout=180)

    def __enter__(self):
        for port in (8002, 8003):
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    raise RuntimeError(f"port {port} is in use (another Flare deployment running?)")
        self.nvflare("prepare", "-n", str(len(SITES)), "--force")
        try:
            self.nvflare("start")  # waits until server and clients are ready
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.nvflare("stop")
        except subprocess.CalledProcessError as e:
            print(f"warning: nvflare poc stop: {e}", flush=True)
        self._kill_leftovers()

    def _kill_leftovers(self) -> None:
        """POC restarts its processes from wrapper scripts; make sure none outlive the test."""
        for sig in (signal.SIGTERM, signal.SIGKILL):
            ps = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True).stdout
            pids = [int(line.split(None, 1)[0]) for line in ps.splitlines()
                    if str(self.workspace) in line and int(line.split(None, 1)[0]) != os.getpid()]
            for pid in pids:
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
            if not pids:
                return
            time.sleep(3)

    def jobs(self) -> list[dict]:
        out = subprocess.run([str(NVFLARE_PYTHON), "-c", LIST_JOBS, ADMIN, str(self.admin_kit)],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout
        return json.loads(out.strip().splitlines()[-1])


def bridge_env(poc: Poc) -> dict:
    return {"ONION_FLARE_STARTUP_KIT": str(poc.admin_kit), "ONION_FLARE_N_CLIENTS": str(len(SITES)),
            "ONION_NVFLARE_PYTHON": str(NVFLARE_PYTHON)}


def test_bridge_calls(poc: Poc):
    # sub-central (examples.echo.walk): 2 rounds, ECHO_N = 1 and 3 -> 5.0, one Flare job
    t0 = time.monotonic()
    run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": 0}}, bridge_env(poc))
    assert run.returncode == 0, run.log[-2000:]
    assert run.output == {"value": 5.0, "n": 4, "rounds": 2, "sites": 2}, run.output
    jobs = poc.jobs()
    assert len(jobs) == 1 and jobs[0]["status"].startswith("FINISHED"), jobs  # stopped by the bridge
    print(f"sub-central: 2 rounds in 1 Flare job, {time.monotonic() - t0:.1f} s", flush=True)

    # one of the two sites: organization 2 = site-2 (ECHO_N = 3): 0 + 3 + 3 = 6
    run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": 0, "org_ids": [2]}}, bridge_env(poc))
    assert run.returncode == 0, run.log[-2000:]
    assert run.output == {"value": 6.0, "n": 3, "rounds": 2, "sites": 1}, run.output
    assert len(poc.jobs()) == 2, poc.jobs()
    print("sub-central on one of two sites: ok", flush=True)

    # a round fails on the sites: reported to the bridge run, the job still stopped
    run = run_as_node("examples.echo", {"method": "walk", "kwargs": {"value": "x"}}, bridge_env(poc))
    assert run.returncode != 0 and "examples.echo.walk" in run.log, run.log[-2000:]
    jobs = poc.jobs()
    assert len(jobs) == 3 and all(j["status"].startswith("FINISHED") for j in jobs), jobs
    print("failing round: reported to the bridge run", flush=True)

    # a method without a sub-central: refused before any Flare job starts
    run = run_as_node("examples.echo", {"method": "echo"}, bridge_env(poc))
    assert run.returncode != 0 and "has no @onion.sub_central" in run.log, run.log[-2000:]
    assert len(poc.jobs()) == 3, poc.jobs()
    print("method without a sub-central: refused", flush=True)


def test_central(poc: Poc):
    """Full chain: a 3-round top-level central, the bridge node runs a sub-central on the deployment."""
    n_jobs = len(poc.jobs())
    old = os.environ.get("DATA_PATH")
    os.environ["DATA_PATH"] = str(PARTITIONS / "partition_2")
    t0 = time.monotonic()
    try:
        result = run_central({BRIDGE_ORG: node_bridge(bridge_env(poc))}, num_rounds=3)
    finally:
        os.environ.pop("DATA_PATH") if old is None else os.environ.__setitem__("DATA_PATH", old)
    assert result["sample_size"] == 3 * MAX_SAMPLES, result["sample_size"]
    assert len(poc.jobs()) == n_jobs + 3, poc.jobs()  # one Flare job per top-level round
    final = result["metrics"]["round 2"]
    print(f"central (onion_mnist): 3 rounds, 3 Flare jobs, {time.monotonic() - t0:.0f} s; "
          f"final round clients: {list(final)}", flush=True)

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="onion-poc-") as tmp:
        tmp = Path(tmp)
        site_config = tmp / "sites.json"
        site_config.write_text(json.dumps({"sites": {
            site: {"runner": "python", "python": sys.executable, "allowed_packages": ["examples.echo", "onion_mnist"],
                   "env": {"DATA_PATH": str(PARTITIONS / f"partition_{i}"), "ECHO_N": str(2 * i + 1)}}
            for i, site in enumerate(SITES)
        }}))
        with Poc(tmp / "poc", site_config) as poc:
            test_bridge_calls(poc)
            test_central(poc)
