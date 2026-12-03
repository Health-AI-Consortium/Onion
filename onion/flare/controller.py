"""OnionController: generic Flare server workflow for Onion envelopes.

Sends one envelope to all sites (in ``FLModel.meta``), waits for them, and writes
the outcome to ``OUTPUT_FILE`` in the job's run directory, which is part of the job
result::

    {"results": [...], "sites": [...], "errors": {"site-x": "..."}}

Passthrough only: one result per site. Reduce mode and sub-rounds are PLAN.md phase 6.
"""
import json
from pathlib import Path

from nvflare.app_common.abstract.fl_model import FLModel
from nvflare.app_common.workflows.model_controller import ModelController

from onion.flare.executor import ENVELOPE_META_KEY, ERROR_META_KEY, RESULT_META_KEY
from onion.protocol import Envelope, Mode

TASK_NAME = "onion"
OUTPUT_FILE = "onion_output.json"


class OnionController(ModelController):
    def __init__(self, envelope_file: str, timeout: int = 0):
        """
        Args:
            envelope_file: the envelope JSON. A relative path is looked up in the server
                app's ``custom`` directory, where ``OnionRecipe`` ships it with the job
                (so large arguments such as model weights stay out of the job config).
            timeout: seconds to wait for the sites; 0 waits forever.
        """
        super().__init__(persistor_id="")  # no model to load or save
        self.envelope_file = envelope_file
        self.timeout = timeout

    def _load_envelope(self) -> Envelope:
        path = Path(self.envelope_file)
        if not path.is_absolute():
            path = Path(self.get_app_dir()) / "custom" / path
        envelope = Envelope.load(path)
        if envelope.mode is not Mode.PASSTHROUGH or envelope.sub_rounds != 1:
            raise NotImplementedError("Only passthrough with sub_rounds=1 is supported (PLAN.md, phase 6)")
        return envelope

    def run(self):
        output = {"results": [], "sites": [], "errors": {}}
        try:
            envelope = self._load_envelope()
            sites = self.sample_clients()
            self.info(f"Running {envelope.package}.{envelope.method} on {sites}")

            replies = self.send_model_and_wait(
                task_name=TASK_NAME,
                data=FLModel(params={}, meta={ENVELOPE_META_KEY: envelope.to_dict()}),
                targets=sites,
                timeout=self.timeout,
            )
            for reply in sorted(replies, key=lambda r: r.meta.get("client_name", "")):
                site = reply.meta.get("client_name")
                if ERROR_META_KEY in reply.meta:
                    output["errors"][site] = reply.meta[ERROR_META_KEY]
                elif RESULT_META_KEY in reply.meta:
                    output["results"].append(reply.meta[RESULT_META_KEY])
                    output["sites"].append(site)
                else:
                    output["errors"][site] = "no result in reply"
            for site in sorted(set(sites) - set(output["sites"]) - set(output["errors"])):
                output["errors"][site] = "no reply (timed out?)"
        except Exception as e:
            output["errors"]["server"] = f"{type(e).__name__}: {e}"
            self.error(output["errors"]["server"])

        path = Path(self.get_run_dir()) / OUTPUT_FILE
        path.write_text(json.dumps(output))
        self.info(f"Wrote {len(output['results'])} results and {len(output['errors'])} errors to {path}")
