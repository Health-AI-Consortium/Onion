"""One Flare job for all rounds of a bridge call (archive/HISTORY.md, part 2, phase 8).

A bridge call (e.g. a sub-central's) can run several rounds. The bridge starts the job
script once per call (:class:`onion.bridge.flare.FlareBridge`), which starts one
*served* Onion job (:class:`~onion.flare.controller.OnionController`) and relays:

- requests: JSON lines on stdin, ``{"envelope": {...}}`` (run one round), or
  ``{"sites": true}`` (the job's sites);
- replies: JSON lines on ``--reply_fd``, ``{"ok": true, "result": {...}}`` (the
  round's result), ``{"ok": true, "sites": [...]}``, or ``{"error": "..."}`` (that
  request failed; the job keeps serving).

The job starts at the first request.

At EOF on stdin it stops the job and exits. Runs in the nvflare environment.

- ``sim``: the simulator runs in a background thread; envelopes go through an inbox
  directory (same machine).
- ``prod``: the job is submitted with the admin startup kit; envelopes go as Flare app
  commands. If the bridge dies without stopping it, the job ends after its idle timeout.
"""
from __future__ import annotations

import json
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import IO

from onion.flare.controller import SITES, SITES_FILE, STATUS, STOP, STOP_FILE, SUBMIT
from onion.flare.recipe import OnionRecipe
from onion.protocol import Envelope

ACTIVE = ("SUBMITTED", "APPROVED", "DISPATCHED", "RUNNING")


def default_username(startup_kit: str) -> str:
    """A Flare admin kit's directory is named after its user, e.g. ``lead@nvidia.com``."""
    name = Path(startup_kit).resolve().name
    return name if "@" in name else "admin@nvidia.com"


def bridge_result(output: dict) -> dict:
    """A round's controller output as its result for the bridge (or ``RuntimeError``)."""
    if output["errors"]:
        raise RuntimeError("; ".join(f"{k}: {v}" for k, v in output["errors"].items()))
    return {"results": output["results"], "sites": output["sites"]}


class SimServedJob:
    """A served job in the Flare simulator, fed through an inbox directory."""

    def __init__(self, n_clients: int, timeout: int = 0, idle_timeout: int = 600, poll: float = 0.2):
        self.n_clients = n_clients
        self.timeout = timeout
        self.idle_timeout = idle_timeout
        self.poll = poll
        self._tmp = tempfile.TemporaryDirectory(prefix="onion-inbox-")
        self.inbox = Path(self._tmp.name)
        self._thread: threading.Thread | None = None
        self._error: BaseException | None = None

    def start(self) -> None:
        from nvflare.recipe import SimEnv

        recipe = OnionRecipe(min_clients=self.n_clients, timeout=self.timeout,
                             idle_timeout=self.idle_timeout, inbox=str(self.inbox))

        def simulate():
            try:
                recipe.execute(SimEnv(num_clients=self.n_clients))
            except BaseException as e:
                self._error = e

        self._thread = threading.Thread(target=simulate, name="onion-simulator", daemon=True)
        self._thread.start()

    def run(self, envelope: Envelope) -> dict:
        round_id = uuid.uuid4().hex
        tmp = self.inbox / f"{round_id}.tmp"
        envelope.dump(tmp)
        tmp.rename(self.inbox / f"{round_id}.envelope.json")
        output = self.inbox / f"{round_id}.output.json"
        while not output.exists():
            if not self._thread.is_alive():
                raise RuntimeError(f"the Flare simulator ended ({self._error or 'no error'})")
            time.sleep(self.poll)
        return json.loads(output.read_text())

    def sites(self) -> list[str]:
        path = self.inbox / SITES_FILE  # written by the controller when the job runs
        while not path.exists():
            if not self._thread.is_alive():
                raise RuntimeError(f"the Flare simulator ended ({self._error or 'no error'})")
            time.sleep(self.poll)
        return json.loads(path.read_text())

    def stop(self) -> None:
        (self.inbox / STOP_FILE).touch()
        if self._thread is not None:
            self._thread.join(timeout=120)
        self._tmp.cleanup()


class ProdServedJob:
    """A served job on a Flare deployment, fed through app commands."""

    def __init__(self, n_clients: int, startup_kit: str, username: str | None = None, timeout: int = 0,
                 idle_timeout: int = 600, name: str = "onion-served", poll: float = 0.5):
        from nvflare.fuel.flare_api.flare_api import new_secure_session

        self.n_clients = n_clients
        self.startup_kit = startup_kit
        self.username = username or default_username(startup_kit)
        self.timeout = timeout
        self.idle_timeout = idle_timeout
        self.name = name
        self.poll = poll
        self.sess = new_secure_session(self.username, startup_kit)
        self.job_id: str | None = None

    def start(self, ready_timeout: float = 300) -> None:
        from nvflare.recipe import ProdEnv

        recipe = OnionRecipe(min_clients=self.n_clients, timeout=self.timeout, name=self.name,
                             idle_timeout=self.idle_timeout)
        env = ProdEnv(startup_kit_location=self.startup_kit, username=self.username)
        self.job_id = recipe.execute(env).job_id
        deadline = time.monotonic() + ready_timeout
        while (status := self.sess.get_job_status(self.job_id)) != "RUNNING":
            if status not in ACTIVE:
                raise RuntimeError(f"Flare job {self.job_id} is {status}, not running")
            if time.monotonic() > deadline:
                raise TimeoutError(f"Flare job {self.job_id} still {status} after {ready_timeout} s; the Flare "
                                   "server may be running its maximum number of jobs")
            time.sleep(self.poll)

    def _command(self, topic: str, data: dict, ready_timeout: float = 60) -> dict:
        """App command; retried while the job is starting (handlers not registered yet)."""
        deadline = time.monotonic() + ready_timeout
        while True:
            try:
                reply = self.sess.do_app_command(self.job_id, topic, data)
            except Exception as e:
                if time.monotonic() > deadline or self.sess.get_job_status(self.job_id) not in ACTIVE:
                    raise RuntimeError(f"Flare job {self.job_id}: app command {topic} failed: {e}") from e
                time.sleep(self.poll)
                continue
            if "error" in reply:
                raise RuntimeError(f"Flare job {self.job_id}: {reply['error']}")
            return reply

    def run(self, envelope: Envelope) -> dict:
        round_id = self._command(SUBMIT, {"envelope": envelope.to_dict()})["round"]
        while (state := self._command(STATUS, {"round": round_id}))["status"] != "done":
            time.sleep(self.poll)
        return state["output"]

    def sites(self) -> list[str]:
        return self._command(SITES, {})["sites"]

    def stop(self, timeout: float = 60) -> None:
        try:
            if self.job_id is not None:
                try:
                    self._command(STOP, {}, ready_timeout=0)
                except RuntimeError:
                    self.sess.abort_job(self.job_id)
                deadline = time.monotonic() + timeout
                while self.sess.get_job_status(self.job_id) in ACTIVE and time.monotonic() < deadline:
                    time.sleep(self.poll)
        finally:
            self.sess.close()


def serve(job, requests: IO[str], replies: IO[str]) -> int:
    """Relay requests to ``job`` until EOF (see the module docs); returns the exit status."""
    started, start_error, served = False, None, 0
    try:
        for line in requests:
            if not line.strip():
                continue
            request = json.loads(line)
            try:
                if start_error is not None:
                    raise RuntimeError(f"the Flare job did not start: {start_error}")
                if not started:
                    try:
                        job.start()
                    except Exception as e:
                        start_error = f"{type(e).__name__}: {e}"
                        raise
                    started = True
                if request.get("sites"):
                    reply = {"ok": True, "sites": job.sites()}
                else:
                    result = bridge_result(job.run(Envelope.from_dict(request["envelope"])))
                    reply = {"ok": True, "result": result}
                    served += 1
            except Exception as e:
                reply = {"error": f"{type(e).__name__}: {e}"}
            replies.write(json.dumps(reply) + "\n")
            replies.flush()
    finally:
        if started:
            job.stop()
    print(f"onion: served {served} round(s) in one Flare job", flush=True)
    return 0
