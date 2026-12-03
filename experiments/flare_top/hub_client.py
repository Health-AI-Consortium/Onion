import nvflare.client as flare
from pathlib import Path
from nvflare.recipe import SimEnv

import torch
from nvflare.app_opt.pt.recipes.fedavg import FedAvgRecipe
import argparse
import json
import base64
from examples.mnist.serialization import encode_config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config_b64", required=True)
    args = parser.parse_args()
    config = json.loads(base64.b64decode(args.config_b64))


    flare.init() # 1. Initializes NVFlare Client API environment.

    while flare.is_running():
        input_model = flare.receive() # 2. Receives model from the FL server.
        # params = input_model.params # 3. Obtain the required information from the received model.

        # config = flare.get_config()

        print(f'hub client: config: {config}')
        recipe = FedAvgRecipe(
            name = "onion - l2",
            min_clients = config['n_clients'],
            num_rounds = config['num_rounds'],
            model = input_model, # params?
            train_script=str(Path(__file__).resolve().parent / "client.py"),
            train_args=f"--config_b64 {encode_config(config)}"
        )



        recipe.add_client_config(config)

        env = SimEnv(num_clients=config['n_clients'])
        run = recipe.execute(env)
        result = run.get_result()
        #TODO: this needs to be un-hardcoded probably (env?)
        global_model = torch.load(f'{result}/server/simulate_job/app_server/FL_global_model.pt')

        output_model = flare.FLModel(params = global_model)
        flare.send(output_model)

if __name__ == "__main__":
    main()