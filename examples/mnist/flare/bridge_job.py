"""Job script for the v6 → Flare bridge (contract: see onion/bridge/flare.py).

Runs the envelope's ``local`` call as a FedAvg job over ``config['sub_rounds']``
(default 1) Flare rounds and returns a result shaped like the example's ``local``
output: the Flare network looks like one big site to the layer above.
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import torch
from nvflare.app_opt.pt.recipes.fedavg import FedAvgRecipe
from nvflare.recipe import SimEnv

from examples.mnist.model import get_model
from examples.mnist.serialization import dict_to_pt, encode_config, pt_to_dict
from onion.protocol import Envelope

CLIENT_SCRIPT = Path(__file__).resolve().parent / "client.py"


def run(envelope: Envelope, n_clients: int) -> dict:
    if envelope.method != "local":
        raise ValueError(f"The MNIST Flare app can only run 'local', not {envelope.method!r}")
    config = envelope.kwargs["config"]
    model_weights = envelope.kwargs.get("model_weights")

    model = get_model(config)
    if model_weights:
        model.load_weights(dict_to_pt(model_weights))

    with tempfile.TemporaryDirectory(prefix="onion-flare-report-") as report_dir:
        recipe = FedAvgRecipe(
            name="onion_v6-flare",
            min_clients=n_clients,
            num_rounds=config.get("sub_rounds", 1),
            model=model,
            train_script=str(CLIENT_SCRIPT),
            train_args=f"--config_b64 {encode_config(config)} --report_dir {report_dir}",
            key_metric="test_accuracy",
        )
        run = recipe.execute(SimEnv(num_clients=n_clients))
        result_dir = Path(run.get_result())

        reports = {p.stem: json.loads(p.read_text()) for p in sorted(Path(report_dir).glob("*.json"))}

    global_model = torch.load(result_dir / "server" / "simulate_job" / "app_server" / "FL_global_model.pt")["model"]
    return {
        "model_weights": pt_to_dict(global_model),
        "sample_size": sum(r["sample_size"] for r in reports.values()),
        "metrics": {site: r["metrics"] for site, r in reports.items()},
    }


if __name__ == "__main__":
    # flare logs to stdout; send everything to stderr so the caller's stdout stays clean
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    parser = argparse.ArgumentParser()
    parser.add_argument("--envelope", required=True)
    parser.add_argument("--n_clients", required=True, type=int)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    result = run(Envelope.load(args.envelope), args.n_clients)
    Path(args.output).write_text(json.dumps(result))

    os._exit(0)  # flare can leave non-daemon threads behind
