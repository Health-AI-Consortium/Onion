"""Flare client script: trains the MNIST example on this site's data each round."""
import argparse
import base64
import json
from pathlib import Path

import nvflare.client as flare
from nvflare.apis.fl_constant import FLMetaKey

from examples.mnist.data import load_mnist
from examples.mnist.train import train_locally


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config_b64", required=True)
    parser.add_argument("--report_dir", default=None,
                        help="(sim) directory where each site writes its last sample size and metrics")
    args = parser.parse_args()
    config = json.loads(base64.b64decode(args.config_b64))

    flare.init()
    site = flare.get_site_name()
    data = load_mnist()

    while flare.is_running():
        input_model = flare.receive()
        results = train_locally(config, input_model.params, data)

        flare.send(flare.FLModel(
            params=results["model_weights"],
            metrics=results["metrics"],
            meta={FLMetaKey.NUM_STEPS_CURRENT_ROUND: results["sample_size"]},
        ))

        if args.report_dir:
            report = {"sample_size": results["sample_size"], "metrics": results["metrics"]}
            (Path(args.report_dir) / f"{site}.json").write_text(json.dumps(report))


if __name__ == "__main__":
    main()
