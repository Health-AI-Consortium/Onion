# from nvflare import
from pathlib import Path

from nvflare.recipe import SimEnv
from nvflare.app_opt.pt.recipes.fedavg import FedAvgRecipe

from examples.mnist.model import get_model
from examples.mnist.serialization import encode_config

n_clients = 2 # these are top-level clients
num_rounds = 5
batch_size = 16

config = {"seed" : 7,
          "num_rounds": 1,
          "n_clients": 2, # these are sub-level clients. should probably not be in config
          "batch_size": batch_size,
          "model" : "default"}

recipe = FedAvgRecipe(
    name="onion-top",
    min_clients=n_clients,
    num_rounds=num_rounds,
    # Model can be specified as class instance or dict config:
    model=get_model(config),
    # Alternative: model={"path": "model.SimpleNetwork", "args": {"seed": 202610}},
    # For pre-trained weights: initial_ckpt="/server/path/to/pretrained.pt",
    train_script=str(Path(__file__).resolve().parent / "hub_client.py"),
    train_args=f"--config_b64 {encode_config(config)}",
)

# recipe.add_client_config(config)
# set_per_site_config(recipe, config)


env = SimEnv(num_clients=n_clients)
run = recipe.execute(env)
result = run.get_result()
print()
print("Simulation completed successfully.")
print("Result can be found in :", result)
print()