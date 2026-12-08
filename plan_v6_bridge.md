# Plan: v6 → v6 bridge (for testing)

Goal: besides v6 → Flare, let a vantage6 bridge node run its sub-central's rounds on a
**lower vantage6 network**. This makes it possible to test the Onion layering (top v6
central → bridge node → sub-central → lower nodes) on vantage6 infrastructure alone,
without Flare. The user's algorithm doesn't change: same `@onion.sub_central`, same
image, same entrypoint.

## Where we stand

The sub-central design (P1/P3) already has the right abstraction. `run_sub_central`
takes a `LowerNetwork` (`onion/v6/sub_central.py`):

- `sites() -> list[str]`: the names of the sites below, sorted;
- `run(envelope) -> {"results": [...], "sites": [...]}`: one round on `envelope.sites`
  (None: all), one result per site in site-name order.

Today only Flare implements it (`FlareBridge.rounds()` yields a `ServedJobScript`), and
in tests `InProcessNetwork`. A v6 → v6 bridge is one more `LowerNetwork`, plus a way
for the entrypoint to choose it.

### What is outdated in `onion/bridge/v6.py`

`connect_from_env` and `run_on_v6` come from before the sub-central design, when the
bridge forwarded the top layer's task as-is. Nothing calls or tests them
(`review_followups.md`, "Dead / stale code").

1. **Not a `LowerNetwork`.** No `sites()`, and `run_on_v6` returns the raw
   `UserClient` results, not `{"results", "sites"}` in site order.
2. **Organizations are ids supplied by the caller.** Now each round names its sites
   (`envelope.sites`, from `BridgeClient.sites_of`), so names have to map to
   lower-server organization ids.
3. **Not wired in.** `entrypoint.is_bridge_node()` and `run_bridge()` assume Flare
   (`FlareBridge`).
4. **Generic env var names** (`SERVER_URL`, `USERNAME`, `PASSWORD`, ...). On a node
   they come from the node config's `algorithm_env`, next to vantage6's own
   (`HOST`, `PORT`, ...). Every other Onion setting is `ONION_*`, which also keeps
   `run_as_node` in the tests clean.
5. **Missing pieces for a real lower server:**
   - no `databases` argument (the lower `local` is `@data(1)`, so a task without a
     database fails there);
   - `collaboration` is optional, but the server needs it;
   - no check for failed runs and no timeout;
   - results aren't mapped back to organizations: `result.from_task` doesn't
     reliably say which org a result came from, so use `run.from_task`, which has
     `organization` and `status`.
6. **The algorithm image has no `vantage6-client`.** I checked: `algorithm-base:4.15`
   fails on `import vantage6.client`, and the Dockerfile installs only the project's
   dependencies, not the `vantage6` group. `UserClient` won't import on a real bridge
   node.
7. Docs that describe it as working: README (two places), `.env.example`,
   `onion/bridge/__init__.py`, and the `MockClient` docstring.

## Phase 1: choosing the bridge in the entrypoint

- `onion/bridge/__init__.py`: add `bridge_from_env(getenv)`. It returns the
  configured bridge (`FlareBridge` or `V6Bridge`, both with `configured` and
  `rounds()`), or None on a regular node. If both are configured, raise
  `ValueError`, so a misconfigured node fails loudly.
- `entrypoint.is_bridge_node()` and `run_bridge()` use it. They no longer name
  `FlareBridge`. Change the "Flare network" wording in log lines and docstrings to
  "network below".
- `FlareBridge` and its tests don't change.

Check: `test_bridge` still passes; a new case checks that both bridges configured is
an error.

### Status after phase 1 (2026-12-08)

- Done as planned. `onion/bridge/v6.py` has a minimal `V6Bridge`: a node is a v6
  bridge node if `ONION_V6_SERVER_URL` is set. Its `rounds()` raises
  `NotImplementedError` until phase 2. The old `connect_from_env` and `run_on_v6`
  are still there; phase 2 replaces them.
- `test_bridge` has a new `test_bridge_selection` and an entrypoint case for a node
  configured as both kinds of bridge.
- Passing: CI lint, `test_bridge`, `test_protocol`, `test_mnist_flat`,
  `test_mnist_v6_central_flare --fast`.

## Phase 2: `V6Bridge` and `V6Network` (`onion/bridge/v6.py`, rewritten)

**`V6Bridge(getenv=os.environ.get)`** reads its settings, mirroring `FlareBridge`:

| Variable | Meaning |
| --- | --- |
| `ONION_V6_SERVER_URL` | lower server, e.g. `https://v6.example.org` (setting it makes the node a v6 bridge node) |
| `ONION_V6_SERVER_PORT`, `ONION_V6_API_PATH` | default `443`, `/api` |
| `ONION_V6_USERNAME`, `ONION_V6_PASSWORD` | lower-layer user |
| `ONION_V6_COLLABORATION` | lower collaboration id (required) |
| `ONION_V6_ORGANIZATIONS` | optional comma-separated subset of its orgs (default: all) |
| `ONION_V6_DATABASES` | JSON list for `task.create(databases=...)`, default `[{"label": "default"}]` |
| `ONION_V6_PRIVATE_KEY` | only if the lower collaboration is encrypted |
| `ONION_V6_TIMEOUT` | seconds per round (default: no timeout) |

`rounds()` is a context manager. It logs in once for the whole bridge call and yields
a `V6Network`.

**`V6Network(client, collaboration, organizations, databases, timeout)`** is a
`LowerNetwork`:

- `sites()`: `client.organization.list(collaboration=...)`, optionally filtered, as
  names. Keep a name → id map. Org names are unique per server, so the names are
  the site names `BridgeClient` shows as pseudo-orgs 1..n.
- `run(envelope)`:
  - fail if `envelope.image` is None (a v6 network can only run images);
  - map `envelope.sites` (None: all) to org ids;
  - `task.create(input_=envelope.to_v6_input(), organizations=ids, collaboration=...,
    image=envelope.image, databases=..., name=f"onion_{method}", ...)`;
  - wait for completion, with the timeout;
  - `run.from_task(task_id)`: if any run isn't `completed`, raise `RuntimeError` with
    its org and the tail of its log;
  - return `{"results": [...], "sites": [...]}`, ordered by site name via each run's
    `organization.id`.
- Keep `client` narrow (`organization.list`, `task.create`, `run.from_task`, a
  wait), so tests can pass a fake.

Notes:

- The image in the envelope is the top layer's image (the token's `image` claim, or
  `ONION_IMAGE`). The lower nodes run it with the same entrypoint and no `ONION_*`
  bridge settings, so it does a plain `wrap_algorithm()`. If a lower node is itself
  configured as a bridge, you get a third layer without any extra code.
- **Dockerfile:** install `vantage6-client==4.15.3` into the image's main env. Either
  add a small `bridge-v6` dependency group and export it alongside `--extra
  examples`, or use one `pip install` line. First check that it resolves together
  with the base image's `vantage6-algorithm-tools` 4.15. Unlike nvflare, it doesn't
  conflict, so no second venv.

Check: unit tests with a fake client (next phase); `docker run ... python -c "import
vantage6.client"` works in the built image.

### Status after phase 2 (2026-12-08)

- `onion/bridge/v6.py` rewritten: `V6Bridge` (settings as in the table above) and
  `V6Network`. `connect_from_env` and `run_on_v6` are gone.
- Findings from the vantage6 4.15 client source:
  - `task.create` asserts a cryptor, so `setup_encryption(None)` is needed even
    without encryption.
  - List endpoints are paginated `{"data": [...]}`, so `V6Network` pages through them
    itself.
  - Results come back decrypted but still as JSON text, so `V6Network` parses them.
  - `UserClient.wait_for_results` has no timeout and no failure check, so
    `V6Network` polls `task/<id>/status` itself, then reads the runs (`run?task_id=`:
    status, log, organization, result).
- Unverified against a real server: that `run` items carry `result`, `log` and
  `organization.id`. The phase 3 fake should follow the same shape, and the real
  deployment test settles it.
- Dockerfile: `pip install --no-deps vantage6-client==<the base image's
  vantage6-common version>` (4.15.4 now). The base image has all its dependencies.
  Checked in a build of that layer on `algorithm-base:4.15`.
- `test_bridge` uses complete `ONION_V6_*` settings: a v6 bridge node with missing
  settings now fails with a `ValueError`. Checked `V6Network` with a throwaway fake
  client: site mapping, subsets, result order, failed run, missing image, settings
  errors. The real tests come in phase 3.

## Phase 3: tests

1. **Unit** (`test/test_v6_bridge.py`, CI):
   - settings parsing and errors, as in `test_bridge.test_bridge_settings`;
   - `V6Network` with a fake `UserClient`: site/id mapping, subset rounds,
     result order, failed run → error with the log tail, missing image → error,
     `databases` passed through.

   The fake goes in `onion/v6/mock.py` (`FakeUserClient`, built on `MockClient`). It
   must return what the **real** 4.15 `UserClient` returns, and that is what's most
   likely to go wrong. Check it against `vantage6/client/__init__.py`: are
   `organization.list` and `run.from_task` paginated `{"data": ...}` or plain lists,
   is `result` already deserialized, and what are the status strings.
2. **Full chain without servers** (`test/test_mnist_v6_central_v6.py`, CI-able,
   seconds). Mocked top v6 (`MockClient` with `bridges=`). The bridge org runs
   `run_sub_central(..., V6Network(FakeUserClient(...)))` in-process, so its rounds
   run `examples.mnist.local` on the fake lower orgs. Same assertions as
   `test_mnist_v6_central_flare`. Reuse its `run_central` helper by moving it to a
   shared place, not by copying it.
3. **Real deployment** (`test/test_v6_prod.py`, manual, like `test_flare_prod`).
   This mirrors the real situation, with **two** vantage6 servers:
   - top server: orgs A and B; B's node is the bridge node;
   - lower server: its own collaboration with orgs C and D.

   B's node config has `algorithm_env` with the `ONION_V6_*` settings, pointing at the
   lower server and its collaboration. Run `main.py` against the top server (central
   on A, `participating_orgs` [A, B]). Check that:
   - the lower tasks show up on the lower server;
   - the final result has both top orgs' metrics.

### Status after phase 3 (2026-12-08)

- **Change to phase 2:** the vantage6 mock client's run records link to their result
  instead of including it, and results name their run. `V6Network` now reads the
  `result` list and joins it to the runs by run id. It no longer expects `result` on
  a run.
- `FakeUserClient` (`onion/v6/mock.py`): a fake lower server with the real 4.x client's
  response shapes:
  - paginated lists;
  - runs with `status`, `log` and `organization`, linking to their result;
  - results naming their run.

  It runs each task in-process per organization, with per-organization env such as
  `DATA_PATH` or `ECHO_N`, and can refuse a task or get stuck.
- `test/test_v6_bridge.py` (CI) covers:
  - settings, and `rounds()` logging in once;
  - the site ↔ organization mapping, with ids out of name order;
  - subsets and result order;
  - an unknown site, a missing image, a crashing run with its log, a refused task;
  - a timeout, which kills the task;
  - the organization filter and a wrong collaboration;
  - pagination;
  - the sub-central over a `V6Network`, including the pseudo-org ids.
- `test/test_mnist_v6_central_v6.py` (CI, ~6 s): the MNIST chain with a fake lower
  v6 server, with the same checks as the Flare chain test. Its shared helpers are now
  in `test/mnist_chain.py`, used by both chain tests.
- `test/test_v6_prod.py` (manual): two real servers, `examples.echo` `walk` on the
  top server's bridge org. It checks the bridge's result and the `onion_walk` tasks
  on the lower server. Not run yet: there are no servers here.
- Passing: all CI tests and lint, plus the full `test_mnist_v6_central_flare`
  (Flare simulator, 1.5 min) after the helper move.

## Phase 4: cleanup and docs

- README:
  - status: "v6 on top of Flare **or** vantage6 (for testing)";
  - the `onion.bridge.v6` line and the layout table;
  - a short "v6 bridge node" section with the env table;
  - the test list.
- `.env.example`: rename the variables to `ONION_V6_*`, and fix the
  `ONION_NVFLARE_ENV` vs `ONION_NVFLARE_PYTHON` note while there.
- Docstrings: `onion/bridge/__init__.py`, the entrypoint module, `MockClient`, and the
  Dockerfile's CMD comment.
- `review_followups.md`: mark the `onion/bridge/v6.py` item as resolved (revived, not
  deleted).
- `PLAN.md`: add this as a phase with a progress line and a "Status after" note, as
  for phases 0–4.

### Status after phase 4 (2026-12-08)

- README:
  - status;
  - entrypoint bullet, with both bridge kinds;
  - sub-central bullet;
  - `onion.bridge.v6`;
  - layout table;
  - new "v6 bridge node" section with the `ONION_V6_*` table;
  - test list and the list of CI tests.

  The old `SERVER_URL`... rows are gone from the "Configure" table.
- `.env.example`: `ONION_V6_*` (commented out); the `ONION_NVFLARE_ENV` note fixed.
- Dockerfile CMD comment; `review_followups.md`: two items marked resolved; `PLAN.md`:
  progress line, a short section, and the bridge node admin's changes.
- Left: run `test.test_v6_prod` once two servers are set up. That also confirms the
  server's response shapes (see phase 2).

## Decisions (2026-12-08)

1. Env vars are named `ONION_V6_*`.
2. Credentials: username and password of a lower-layer user.
3. No mock lower network inside the bridge container. The in-process chain test
   (phase 3, test 2) and the real-server test cover it.
4. Testing: everything local is mocked (unit and chain tests). The real
   deployment test uses two separate vantage6 servers, as in a real setup.

Out of scope: deployment concerns such as network whitelisting, 2FA, image allowlists,
encryption keys and timeouts. They are ordinary node and network admin setup, and
vantage6 already supports them.
