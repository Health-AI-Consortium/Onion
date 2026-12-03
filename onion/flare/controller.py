"""OnionController: generic Flare server workflow for Onion envelopes.

Sends an envelope to all sites (in ``FLModel.meta``), waits for them, and writes the
outcome to ``OUTPUT_FILE`` in the job's run directory, which is part of the job
result::

    {"mode": "passthrough", "results": [...], "sites": [...], "errors": {"site-x": "..."}}
    {"mode": "reduce", "reduced": ..., "sites": [...], "sub_rounds": n, "errors": {...}}

- Passthrough: one round, one result per site.
- Reduce: ``envelope.sub_rounds`` rounds; after each, the envelope's reducer combines
  the sites' results here on the server (:mod:`onion.reduce`; only reducers this
  server allows), and ``envelope.feedback`` carries the reduced result into the next
  round's kwargs. Only the reduced result leaves the server. A failing site stops
  the job (no partial reduce).
"""
import json
from pathlib import Path

from nvflare.app_common.abstract.fl_model import FLModel
from nvflare.app_common.workflows.model_controller import ModelController

from onion.flare.executor import ENVELOPE_META_KEY, ERROR_META_KEY, RESULT_META_KEY
from onion.protocol import Envelope, Mode
from onion.reduce import run_sub_rounds

TASK_NAME = "onion"
OUTPUT_FILE = "onion_output.json"


class SiteErrors(RuntimeError):
    def __init__(self, errors: dict):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


class OnionController(ModelController):
    def __init__(self, envelope_file: str, timeout: int = 0):
        """
        Args:
            envelope_file: the envelope JSON. A relative path is looked up in the server
                app's ``custom`` directory, where ``OnionRecipe`` ships it with the job
                (so large arguments such as model weights stay out of the job config).
            timeout: seconds to wait for the sites in each round; 0 waits forever.
        """
        super().__init__(persistor_id="")  # no model to load or save
        self.envelope_file = envelope_file
        self.timeout = timeout

    def _load_envelope(self) -> Envelope:
        path = Path(self.envelope_file)
        if not path.is_absolute():
            path = Path(self.get_app_dir()) / "custom" / path
        return Envelope.load(path)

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

    def _run_reduce(self, envelope: Envelope, sites: list[str], output: dict) -> None:
        def run_round(call: Envelope, sub_round: int):
            self.info(f"Sub-round {sub_round + 1}/{envelope.sub_rounds}")
            results, ok_sites, errors = self._run_round(call, sites)
            if errors:
                raise SiteErrors(errors)
            output["sub_rounds"] = sub_round + 1
            return results, ok_sites

        output["reduced"], output["sites"] = run_sub_rounds(envelope, run_round)

    def run(self):
        output = {"mode": None, "sites": [], "errors": {}}
        try:
            envelope = self._load_envelope()
            output["mode"] = envelope.mode.value
            sites = self.sample_clients()
            self.info(f"Running {envelope.package or envelope.image}.{envelope.method} on {sites} "
                      f"({envelope.mode.value})")
            if envelope.mode is Mode.REDUCE:
                output["sub_rounds"] = 0
                self._run_reduce(envelope, sites, output)
            else:
                output["results"], output["sites"], output["errors"] = self._run_round(envelope, sites)
        except SiteErrors as e:
            output["errors"].update(e.errors)
        except Exception as e:
            output["errors"]["server"] = f"{type(e).__name__}: {e}"
            self.error(output["errors"]["server"])

        if output["errors"]:  # no partial results
            output.pop("results", None)
            output.pop("reduced", None)
        path = Path(self.get_run_dir()) / OUTPUT_FILE
        path.write_text(json.dumps(output))
        self.info(f"Wrote {output['mode']} output ({len(output['errors'])} errors) to {path}")
