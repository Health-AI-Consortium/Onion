"""OnionController: generic Flare server workflow for Onion envelopes.

Runs envelopes one at a time as they arrive, for one bridge call (one or more rounds,
e.g. a sub-central's; see :mod:`onion.flare.serve`). Each envelope is one round: it is
sent to its sites (``envelope.sites``, or all sites of the job; in ``FLModel.meta``),
the controller waits for them, and the round's output is one result per site (none if
any site failed)::

    {"results": [...], "sites": [...], "errors": {"site-x": "..."}}

Envelopes arrive

- as Flare app commands (deployments; they time out after a few seconds, so they
  only queue and report): ``onion.submit`` ``{"envelope": {...}}`` → ``{"round": id}``,
  ``onion.status`` ``{"round": id}`` → ``{"status": "queued"|"running"|"done",
  "output"?}``, ``onion.sites`` → ``{"sites": [...]}`` (the job's sites, sorted),
  ``onion.stop``;
- or, with ``inbox`` (the simulator, which has no admin interface; same machine as
  the bridge): as ``<id>.envelope.json`` files in that directory; the output goes to
  ``<id>.output.json``. The job's sites are in ``sites.json``, and a ``STOP`` file
  ends the job.

The job also ends after ``idle_timeout`` seconds without envelopes (e.g. when the
bridge died without stopping it).
"""
import json
import os
import queue
import threading
import time
import uuid
from pathlib import Path

from nvflare.app_common.abstract.fl_model import FLModel
from nvflare.app_common.workflows.model_controller import ModelController

from onion.flare.executor import ENVELOPE_META_KEY, ERROR_META_KEY, RESULT_META_KEY
from onion.protocol import Envelope

TASK_NAME = "onion"
OUTPUT_FILE = "onion_output.json"
SUBMIT, STATUS, SITES, STOP = "onion.submit", "onion.status", "onion.sites", "onion.stop"
STOP_FILE = "STOP"
SITES_FILE = "sites.json"
KEEP_FINISHED_ROUNDS = 20  # outputs kept for status queries


class OnionController(ModelController):
    def __init__(self, timeout: int = 0, idle_timeout: int = 600, inbox: str | None = None):
        """
        Args:
            timeout: seconds to wait for the sites in each round; 0 waits forever.
            idle_timeout: end the job after this many seconds without envelopes (0: never).
            inbox: take envelopes from this directory instead of app commands.
        """
        super().__init__(persistor_id="")  # no model to load or save
        self.timeout = timeout
        self.idle_timeout = idle_timeout
        self.inbox = inbox
        self._queue: queue.Queue = queue.Queue()
        self._rounds: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sites: list[str] = []

    def _run_round(self, envelope: Envelope, sites: list[str]) -> tuple[list, list, dict]:
        """Send ``envelope`` to ``sites``; return (results, sites that replied, errors)."""
        replies = self.send_model_and_wait(
            task_name=TASK_NAME,
            data=FLModel(params={}, meta={ENVELOPE_META_KEY: envelope.to_dict()}),
            targets=sites,
            timeout=self.timeout,
        )
        results, ok_sites, errors = [], [], {}
        for reply in sorted(replies, key=lambda r: r.meta.get("client_name", "")):
            site = reply.meta.get("client_name")
            if ERROR_META_KEY in reply.meta:
                errors[site] = reply.meta[ERROR_META_KEY]
            elif RESULT_META_KEY in reply.meta:
                results.append(reply.meta[RESULT_META_KEY])
                ok_sites.append(site)
            else:
                errors[site] = "no result in reply"
        for site in sorted(set(sites) - set(ok_sites) - set(errors)):
            errors[site] = "no reply (timed out?)"
        return results, ok_sites, errors

    def _execute(self, envelope: Envelope) -> dict:
        """Run one envelope (one round) on all sites; the output dict (see the module docs)."""
        output = {"sites": [], "errors": {}}
        try:
            sites = list(envelope.sites or self._sites)
            unknown = sorted(set(sites) - set(self._sites))
            if unknown:
                raise ValueError(f"not sites of this job: {unknown} (its sites: {self._sites})")
            self.info(f"Running {envelope.package or envelope.image}.{envelope.method} on {sites}")
            output["results"], output["sites"], output["errors"] = self._run_round(envelope, sites)
        except Exception as e:
            output["errors"]["server"] = f"{type(e).__name__}: {e}"
            self.error(output["errors"]["server"])
        if output["errors"]:  # no partial results
            output.pop("results", None)
        return output

    def _write_output(self, output: dict) -> None:
        path = Path(self.get_run_dir()) / OUTPUT_FILE
        path.write_text(json.dumps(output))
        self.info(f"Wrote {path}")

    # --- serving --------------------------------------------------------------

    def _enqueue(self, envelope: Envelope, round_id: str | None = None) -> str:
        round_id = round_id or uuid.uuid4().hex
        with self._lock:
            self._rounds[round_id] = {"status": "queued"}
        self._queue.put((round_id, envelope))
        return round_id

    def _on_submit(self, topic, data, fl_ctx) -> dict:
        try:
            envelope = Envelope.from_dict((data or {})["envelope"])
        except Exception as e:
            return {"error": f"invalid envelope: {type(e).__name__}: {e}"}
        if self._stop.is_set():
            return {"error": "this Onion job is stopping"}
        return {"round": self._enqueue(envelope)}

    def _on_status(self, topic, data, fl_ctx) -> dict:
        with self._lock:
            state = self._rounds.get((data or {}).get("round"))
            return dict(state) if state else {"error": "unknown round"}

    def _on_sites(self, topic, data, fl_ctx) -> dict:
        return {"sites": list(self._sites)}

    def _on_stop(self, topic, data, fl_ctx) -> dict:
        self._stop.set()
        return {"stopping": True}

    def _scan_inbox(self) -> None:
        inbox = Path(self.inbox)
        if (inbox / STOP_FILE).exists():
            self._stop.set()
            return
        for path in sorted(inbox.glob("*.envelope.json")):
            round_id = path.name[:-len(".envelope.json")]
            if round_id in self._rounds:
                continue
            try:
                envelope = Envelope.load(path)
            except Exception as e:
                self._rounds[round_id] = {"status": "done"}
                self._write_inbox_output(round_id, {"sites": [], "errors": {
                    "server": f"invalid envelope: {type(e).__name__}: {e}"}})
                continue
            self._enqueue(envelope, round_id)

    def _write_inbox_output(self, round_id: str, output: dict) -> None:
        tmp = Path(self.inbox) / f"{round_id}.output.json.tmp"
        tmp.write_text(json.dumps(output))
        os.replace(tmp, Path(self.inbox) / f"{round_id}.output.json")

    def run(self) -> None:
        self._sites = sorted(self.sample_clients())  # the sites that joined this job
        if self.inbox is None:
            for topic, handler in ((SUBMIT, self._on_submit), (STATUS, self._on_status), (SITES, self._on_sites),
                                   (STOP, self._on_stop)):
                self.engine.register_app_command(topic, handler)
        else:
            tmp = Path(self.inbox) / f"{SITES_FILE}.tmp"
            tmp.write_text(json.dumps(self._sites))
            os.replace(tmp, Path(self.inbox) / SITES_FILE)
        self.info(f"Serving Onion envelopes on {self._sites} from {self.inbox or 'app commands'} "
                  f"(idle timeout {self.idle_timeout} s)")
        last_activity, served = time.monotonic(), 0
        while not self.abort_signal.triggered:
            if self.inbox is not None:
                self._scan_inbox()
            if self._stop.is_set() and self._queue.empty():
                self.info("Stop requested: ending")
                break
            try:
                round_id, envelope = self._queue.get(timeout=0.2)
            except queue.Empty:
                if self.idle_timeout and time.monotonic() - last_activity > self.idle_timeout:
                    self.info(f"No envelopes for {self.idle_timeout} s: ending")
                    break
                continue
            with self._lock:
                self._rounds[round_id]["status"] = "running"
            output = self._execute(envelope)
            if self.inbox is not None:
                self._write_inbox_output(round_id, output)
            with self._lock:
                self._rounds[round_id].update(status="done", output=output, finished=time.monotonic())
                self._prune()
            served += 1
            last_activity = time.monotonic()
        self._stop.set()
        self._write_output({"rounds": served})

    def _prune(self) -> None:
        finished = sorted((r["finished"], k) for k, r in self._rounds.items() if r["status"] == "done"
                          and "finished" in r)
        for _, round_id in finished[:-KEEP_FINISHED_ROUNDS]:
            if self.inbox is None:  # inbox round ids must stay known, or the file is picked up again
                del self._rounds[round_id]
            else:
                self._rounds[round_id].pop("output", None)
