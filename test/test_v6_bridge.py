"""The v6 → v6 bridge (``onion.bridge.v6``) against a fake lower vantage6 server.

``FakeUserClient`` (``onion.v6.mock``) stands in for a logged-in ``UserClient`` on the
lower server; it runs each task's method in this process, per organization. A real
lower server is covered by ``test.test_v6_prod`` (manual).

Run from the repo root (vantage6 env): python -m test.test_v6_bridge
"""
import onion.bridge.v6 as v6
from onion.bridge.v6 import V6Bridge, V6Network
from onion.protocol import Envelope
from onion.v6.mock import FakeUserClient
from onion.v6.sub_central import run_sub_central
from test.test_bridge import expect

IMAGE = "registry.example.org/onion/echo:1"
COLLABORATION = 2
# ids not in name order, so the site order (by name) differs from the id order
ORGS = {3: "zeta", 7: "alpha", 9: "mid"}
ENV = {3: {"ECHO_N": "1"}, 7: {"ECHO_N": "2"}, 9: {"ECHO_N": "3"}}
SETTINGS = {"ONION_V6_SERVER_URL": "https://lower.example.org", "ONION_V6_USERNAME": "bridge",
            "ONION_V6_PASSWORD": "pw", "ONION_V6_COLLABORATION": str(COLLABORATION)}


def lower(**kwargs) -> FakeUserClient:
    return FakeUserClient("examples.echo", ORGS, COLLABORATION, ENV, **kwargs)


def walk(value=0, sites=None) -> Envelope:
    return Envelope(method="walk", kwargs={"value": value}, image=IMAGE, package="examples.echo", sites=sites)


def test_settings():
    def bridge(**env):
        return V6Bridge({**SETTINGS, **env}.get)

    assert not V6Bridge({}.get).configured
    b = bridge()
    assert b.configured and (b.port, b.api_path, b.collaboration) == ("443", "/api", COLLABORATION)
    assert (b.organizations, b.databases, b.private_key, b.timeout) == (None, [{"label": "default"}], None, None)
    b = bridge(ONION_V6_SERVER_PORT="7601", ONION_V6_API_PATH="/server", ONION_V6_ORGANIZATIONS="3, 9",
               ONION_V6_DATABASES='[{"label": "mnist"}]', ONION_V6_PRIVATE_KEY="/key.pem", ONION_V6_TIMEOUT="90")
    assert (b.port, b.api_path, b.organizations) == ("7601", "/server", [3, 9])
    assert (b.databases, b.private_key, b.timeout) == ([{"label": "mnist"}], "/key.pem", 90.0)

    for name in ("ONION_V6_USERNAME", "ONION_V6_PASSWORD", "ONION_V6_COLLABORATION"):
        e = expect(ValueError, lambda: V6Bridge({k: v for k, v in SETTINGS.items() if k != name}.get))
        assert name in str(e), e
    for bad in ({"ONION_V6_COLLABORATION": "top"}, {"ONION_V6_ORGANIZATIONS": "alpha"},
                {"ONION_V6_DATABASES": '{"label": "x"}'}):
        e = expect(ValueError, lambda: bridge(**bad))
        assert next(iter(bad)) in str(e), e

    # one bridge call: logs in at the first round, once, then can't be used again
    clients = []
    b = bridge(ONION_V6_ORGANIZATIONS="3,7", ONION_V6_TIMEOUT="5")
    b.connect = lambda: clients.append(lower()) or clients[-1]
    with b:
        assert clients == []  # nothing yet
        assert sorted(b.sites()) == ["alpha", "zeta"] and b.session().timeout == 5.0
        b.run(walk())
        b.run(walk())
    assert len(clients) == 1 and len(clients[0].tasks) == 2
    e = expect(RuntimeError, lambda: b.run(walk()))
    assert "already ended" in str(e), e

    # around an already logged-in client: no settings, no login
    client = lower()
    b = V6Bridge.from_client(client, COLLABORATION, organizations=[9])
    assert sorted(b.sites()) == ["mid"] and b.run(walk())["sites"] == ["mid"] and len(client.tasks) == 1
    expect(RuntimeError, lambda: V6Bridge({}.get).sites())  # not configured
    print("v6 bridge settings: ok", flush=True)


def test_network():
    client = lower()
    network = V6Network(client, COLLABORATION)
    assert sorted(network.sites()) == ["alpha", "mid", "zeta"]
    assert network.site_ids() == {"alpha": 7, "mid": 9, "zeta": 3}

    # all sites: one task on all organizations; results in site-name order
    out = network.run(walk(value=1))
    assert out["sites"] == ["alpha", "mid", "zeta"], out
    assert [r["n"] for r in out["results"]] == [2, 3, 1], out  # ECHO_N of alpha, mid, zeta
    assert [r["value"] for r in out["results"]] == [3, 4, 2], out
    task = client.tasks[-1]
    assert sorted(task["organizations"]) == [3, 7, 9] and task["collaboration"] == COLLABORATION
    assert (task["image"], task["name"], task["databases"]) == (IMAGE, "onion_walk", [{"label": "default"}])
    assert task["input_"] == {"method": "walk", "args": [], "kwargs": {"value": 1}}, task

    # a subset of the sites
    out = network.run(walk(sites=["zeta", "alpha"]))
    assert out["sites"] == ["alpha", "zeta"] and [r["n"] for r in out["results"]] == [2, 1], out
    assert sorted(client.tasks[-1]["organizations"]) == [3, 7]

    # errors: an unknown site, no image (before any task); a crashing run (with its log)
    n_tasks = len(client.tasks)
    e = expect(ValueError, lambda: network.run(walk(sites=["nowhere"])))
    assert "nowhere" in str(e) and "alpha" in str(e), e
    e = expect(ValueError, lambda: network.run(Envelope(method="walk", package="examples.echo")))
    assert "no image" in str(e), e
    assert len(client.tasks) == n_tasks
    e = expect(RuntimeError, lambda: network.run(walk(value="x")))
    assert "alpha: crashed" in str(e) and "TypeError" in str(e), e

    # the organizations setting: a subset; one that isn't in the collaboration
    assert sorted(V6Network(lower(), COLLABORATION, organizations=[9, 3]).sites()) == ["mid", "zeta"]
    e = expect(ValueError, lambda: V6Network(lower(), COLLABORATION, organizations=[3, 4]).sites())
    assert "[4]" in str(e), e
    e = expect(RuntimeError, lambda: V6Network(lower(), COLLABORATION + 1).sites())  # wrong collaboration
    assert "no organizations" in str(e), e

    # the server refuses the task (e.g. no permission)
    refusing = lower()
    refusing.task.create = lambda **kwargs: {"msg": "you lack the permission to do that"}
    e = expect(RuntimeError, lambda: V6Network(refusing, COLLABORATION).run(walk()))
    assert "lack the permission" in str(e), e

    # a round that takes too long: killed, and the bridge call fails
    stuck = lower(stuck=True)
    e = expect(TimeoutError, lambda: V6Network(stuck, COLLABORATION, timeout=0.05, interval=0.01).run(walk()))
    assert "ONION_V6_TIMEOUT" in str(e) and stuck.killed == [1], (e, stuck.killed)

    # pagination: lists longer than a page
    old = v6.PER_PAGE
    v6.PER_PAGE = 2
    try:
        paged = V6Network(lower(), COLLABORATION)
        assert sorted(paged.sites()) == ["alpha", "mid", "zeta"]
        assert [r["n"] for r in paged.run(walk())["results"]] == [2, 3, 1]
    finally:
        v6.PER_PAGE = old
    print("v6 network (fake lower server): ok", flush=True)


def test_sub_central():
    """The sub-central's client sees the lower organizations as sites 1..n, by name."""
    client = lower()
    result = run_sub_central("examples.echo", {"method": "walk", "kwargs": {"value": 0}},
                             V6Bridge.from_client(client, COLLABORATION), image=IMAGE)
    assert abs(result.pop("value") - 2 * 14 / 6) < 1e-9, result  # weighted by ECHO_N
    assert result == {"n": 6, "rounds": 2, "sites": 3}, result
    assert len(client.tasks) == 2 and all(t["image"] == IMAGE for t in client.tasks)

    # organization 2 below the bridge is "mid" (1=alpha, 2=mid, 3=zeta): lower org 9
    client = lower()
    result = run_sub_central("examples.echo", {"method": "walk", "kwargs": {"value": 0, "org_ids": [2]}},
                             V6Bridge.from_client(client, COLLABORATION), image=IMAGE)
    assert result == {"value": 6, "n": 3, "rounds": 2, "sites": 1}, result
    assert [t["organizations"] for t in client.tasks] == [[9], [9]]
    print("sub-central over the v6 network: ok", flush=True)


if __name__ == "__main__":
    test_settings()
    test_network()
    test_sub_central()
