# Flare on top (experiment)

Earlier experiment for the reverse direction: a top-level Flare FedAvg job
(`top_job.py`) whose clients (`hub_client.py`) each start a nested, simulated
Flare job with `examples/mnist/flare/client.py` (since removed; see the git history).

Not maintained and not expected to work as-is: `hub_client.py` passes the received
`FLModel` as the recipe's `model`, calls `recipe.add_client_config`, and loads
`FL_global_model.pt` without taking out `['model']`. Kept as a starting point for
Flare → (other platform) bridging; see archive/PLAN.md, "Later".
