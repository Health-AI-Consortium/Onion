"""v6 → v6 bridge on a real deployment: two vantage6 servers (manual; not in CI).

    this test ──> top server: task "walk" on the bridge org
                    └─ bridge node: examples.echo.walk_central (sub-central, 2 rounds)
                         └─ each round ──> lower server: task "onion_walk" on its orgs

What has to exist (set up by hand):

- An image with ``PKG_NAME=examples.echo``, pushed where both servers' nodes can pull
  it: build the base image (``docker build -t <base> .``), then
  ``docker build -f Dockerfile.example --build-arg ONION_BASE=<base> --build-arg PKG_NAME=examples.echo -t <image> .``
- Top server: a collaboration with the bridge org; its node allows the image and has
  the ``ONION_V6_*`` settings in its ``algorithm_env`` (see ``onion.bridge.v6.V6Bridge``),
  pointing at the lower server and collaboration, and can reach the lower server.
- Lower server: a collaboration whose nodes allow the image and have the database
  label the bridge sends (``ONION_V6_DATABASES``, default ``default``).
- A JSON config (gitignored location of your choice)::

    {
      "image": "<image>",
      "top":   {"url": "https://top.example.org", "port": 443, "api_path": "/api",
                "username": "...", "password": "...", "collaboration": 1,
                "bridge_org": 2, "databases": [{"label": "default"}]},
      "lower": {"url": "https://lower.example.org", "port": 443, "api_path": "/api",
                "username": "...", "password": "...", "collaboration": 1,
                "organizations": [3, 4]}
    }

  ``lower.organizations``: the orgs the bridge is set up to use (default: all orgs of
  the collaboration). The lower user is only used to check the bridge's tasks there;
  ``private_key`` (either server) if that collaboration is encrypted.

Checks: the bridge's result (2 rounds on all lower orgs; with ``ECHO_N`` unset on the
lower nodes each adds 1 per round, so ``value`` 2), and that 2 ``onion_walk`` tasks
with the image appeared in the lower collaboration, each on all lower orgs.

Run from the repo root: python -m test.test_v6_prod <config.json>
"""
import json
import sys
import time

from vantage6.client import UserClient

from onion.bridge.v6 import V6Network


def connect(server: dict) -> UserClient:
    client = UserClient(server["url"], server.get("port", 443), server.get("api_path", "/api"), log_level="warn")
    client.authenticate(server["username"], server["password"])
    client.setup_encryption(server.get("private_key"))
    return client


def main(config: dict) -> None:
    top, lower = config["top"], config["lower"]
    top_client, lower_client = connect(top), connect(lower)
    lower_network = V6Network(lower_client, lower["collaboration"], lower.get("organizations"))
    lower_orgs = sorted(lower_network.site_ids().values())
    before = max((t["id"] for t in lower_network._list("task", collaboration_id=lower["collaboration"])), default=0)

    start = time.monotonic()
    task = top_client.task.create(
        input_={"method": "walk", "kwargs": {"value": 0}},
        organizations=[top["bridge_org"]],
        collaboration=top["collaboration"],
        image=config["image"],
        databases=top.get("databases", [{"label": "default"}]),
        name="onion_v6_prod_test",
        description="onion: v6 -> v6 bridge test (test.test_v6_prod)",
    )
    assert "id" in task, f"top server didn't create the task: {task}"
    top_client.wait_for_task_completion(top_client.request, task["id"], 2, False)
    runs = top_client.request("run", params={"task_id": task["id"]})["data"]
    assert [run["status"] for run in runs] == ["completed"], \
        "bridge run failed:\n" + "\n".join(f"{run['status']}\n{run.get('log')}" for run in runs)
    (result,) = [json.loads(r["result"]) for r in top_client.result.from_task(task["id"])["data"]]
    print(f"bridge result after {time.monotonic() - start:.0f} s: {result}", flush=True)

    assert result == {"value": 2.0, "n": len(lower_orgs), "rounds": 2, "sites": len(lower_orgs)}, result
    new = [t for t in lower_network._list("task", collaboration_id=lower["collaboration"]) if t["id"] > before]
    walks = [t for t in new if t["name"] == "onion_walk"]
    assert len(walks) == 2 and all(t["image"] == config["image"] for t in walks), new
    for t in walks:
        orgs = sorted(run["organization"]["id"] for run in lower_network._list("run", task_id=t["id"]))
        assert orgs == lower_orgs, (t["id"], orgs, lower_orgs)
    print(f"v6 -> v6 bridge on two servers: ok (lower tasks {[t['id'] for t in walks]})", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with open(sys.argv[1]) as fp:
        main(json.load(fp))
