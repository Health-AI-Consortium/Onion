"""
Main entry point: run the MNIST example's ``central`` on a vantage6 server.

Credentials and the algorithm image come from ``credentials.py`` (gitignored).
"""
import json
import time

from vantage6.client import UserClient as Client

import credentials


def main(client: Client, input_: dict, collaboration: int, organizations: list):
    """Create a task on ``organizations`` and wait for its results."""
    task = client.task.create(
        input_=input_,
        organizations=organizations,
        image=credentials.algorithm_image,
        collaboration=collaboration,
        name="onion_central",
        description="central part of onion (top level)",
    )
    return client.wait_for_results(task.get("id"))


if __name__ == "__main__":

    config = {
        "num_rounds": 3,
        "participating_orgs": [2, 3],
        "seed": 7,
        "sub_rounds": 1
    }
    flat_config = config
    flat_config['participating_orgs'] = [4,5,6,7]

    client = Client(credentials.server_url, credentials.server_port, credentials.server_api,
                    log_level="debug")
    client.authenticate(credentials.username, credentials.password)
    # client.setup_encryption(credentials.private_key)

    task_input = {"method": "central", "kwargs": {"config": flat_config}}
    collaboration = 2  # 1 = top level, 2 = flat

    # central runs on one org, which dispatches `local` to the participating orgs
    results = main(client, task_input, collaboration, flat_config["participating_orgs"][:1])

    with open(f"onion_results_{time.time()}.json", "w") as fp:
        json.dump(results, fp)
