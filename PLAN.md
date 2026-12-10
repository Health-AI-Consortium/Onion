# Onion: plan for the next phases

Scope is unchanged: **vantage6 (v4.x) on top, NVIDIA FLARE below.** The earlier plan
(phases 0–8), the concern review and the responses to it are in `archive/`. This plan
picks up from there. The numbers P1–P9 refer to the to-do list in
`archive/concern_review_response.md`. Priorities and changes to that list come from
`next_phase_planning.md`.

## Progress

- [x] Plan written (2026-12-07)
- [x] Phase 0: leftover direct actions from the concern review (S8, D5, D12); one Flare job path (2026-12-07)
- [x] Phase 1: sub-central only (P1) (2026-12-07)
- [x] Phase 2: site selection in the stand-in client (P3) (2026-12-07)
- [x] Phase 3: v6-compatible allowlists (P6) (2026-12-07)
- [x] Phase 4: runner hardening (P7) (2026-12-07)
- [x] v6 → v6 bridge, for testing (2026-12-08; plan and status: `plan_v6_bridge.md`)

Backlog, in no particular order: P2, P4, P5, P8, P9 (see "Backlog").

## Decided before phase 1

**D10 (2026-12-07): per-site results may leave the Flare server.** Once reduce mode is
gone, a sub-central sees every site's result in the bridge container, on the v6 bridge
node. That is accepted, and the README says so: a Flare network that requires "no
per-site result leaves our server" can't join this way.

## Phase 0: leftover direct actions

These were marked "Direct action" in the review but haven't been done yet:

- **S8:** add a comment at `onion/flare/executor.py` (`run_dir.chmod(0o733)`). It
  should say that the `0o700` `TemporaryDirectory` parent is what keeps other local
  users out.
- **D5:** move `torch` and `kagglehub` to `[project.optional-dependencies] examples`.
  Then:
  - use `--extra examples` in the Dockerfile's `uv export` and in the CI sync;
  - regenerate `uv.lock`;
  - add a README line saying the MNIST examples need `onion[examples]`.
- **D12:** remove `deploy/nvflare-env/` and pin `nvflare==2.9.1` in the `nvflare`
  group. Build `/opt/onion-nvf` from the locked group with `uv export --only-group
  nvflare` (inline in the Dockerfile or in `scripts/install-nvflare-env.sh`). Then
  update the references:
  - Dockerfile;
  - README;
  - `onion/bridge/flare.py`;
  - the stale `ONION_BRIDGE_URL` comment in the Dockerfile.
- **One Flare job path (decided 2026-12-07).** The bridge only uses the served job
  (`FlareBridge.rounds()`: one Flare job per bridge call, one envelope per round).
  Remove the one-envelope path:
  - `FlareBridge.run`, `run_job_script`, `run_flare_job`;
  - custom job scripts (`ONION_FLARE_JOB_SCRIPT`);
  - `job.py`'s `--envelope`/`--output` mode;
  - `OnionController(envelope_file=...)`;
  - `examples/mnist/flare/` and `test.test_mnist_v6_flare`.

  Until phase 1 removes them, passthrough and reduce run as a served job with one
  round.

Check: CI tests pass; the example image builds; `test.test_docker_executor` passes.

### Status after phase 0 (2026-12-07)

- Done as planned. The nvflare venv is built inline in the Dockerfile (no script).
  `uv.lock` was regenerated: same packages and versions.
- The bridge now always runs `onion/flare/job.py` as a served job (no `--serve` flag
  any more). Passthrough and reduce are a served job with one round. `OnionRecipe` and
  `OnionController` lost their envelope arguments.
- `test_bridge` fakes the Flare side with a fake `ONION_NVFLARE_PYTHON` that runs a
  fake serve script, so there is no test hook in the bridge. `test_flare_job` runs all
  its cases in one served simulator job.
- All tests pass:
  - CI tests and lint;
  - `test_flare_job` (8 envelopes in one simulator job, 45 s);
  - full `test_mnist_v6_central_flare`;
  - `test_docker_executor` (image rebuilt; nvflare 2.9.1 in `/opt/onion-nvf`);
  - `test_flare_prod`: a one-round bridge call takes 16.4 s on the local
    deployment, close to the earlier one-shot job (~15 s).

## Phase 1: sub-central only (P1)

Covers S4, S9, D7, D9, D10. A bridge node always runs the method's sub-central. A
method without one fails with a clear error, for example: "`pkg.local` has no
`@onion.sub_central`; a bridge node only runs sub-centrals".

**Remove:**
- `onion/reducible.py`, `onion/reduce.py`, `ONION_ALLOWED_REDUCERS`;
- `Mode` (`PASSTHROUGH`/`REDUCE`) and the envelope fields `mode`, `reducer`,
  `feedback`, `sub_rounds`;
- `wrap_results`, `is_bridge_result`, `flatten_results` and `RESULT_KEY`. Bridge results no
  longer travel up wrapped: the sub-central's return value *is* the bridge's result.
- `install_flattening` in the entrypoint (the central container then just runs
  `wrap_algorithm()`), and `forward()` / `make_envelope`'s reduce branch;
- the reduce path in `OnionController` (`_run_reduce`, `"mode"` in its output);
- `examples/mnist_reduce`, `echo.step`, `test/test_reduce.py`, and the reduce and
  flattening cases in `test_protocol`, `test_bridge`, `test_flare_job` and
  `test_mnist_v6_central_flare`;

**Change:**
- **Protocol 3:** `Envelope{method, args, kwargs, image, package, version}`, meaning
  "run this method on these sites". Phase 2 adds `sites` before anyone uses version
  3, so both changes go into the same version.
- **Served job output per round:** `{"results": [...], "sites": [...], "errors":
  {...}}`, consumed by `BridgeClient` directly (no `flatten_results`).
- **`onion.sub_central`:** drop the `REDUCE_ATTR` exclusivity check.
- **`MockClient(bridges=...)`:** a bridge org returns one result (the sub-central's
  return value) instead of a wrapped list.
- **Docs:** update the README sections on modes, the file table and "What the user ends
  up changing", plus the module docstrings that mention passthrough or reduce.

**Tests:**
- `test_bridge` (CI): entrypoint with a sub-central, the error for a method without
  one, and the stand-in client;
- `test_flare_job`: served job with echo rounds and a failing round;
- `test_mnist_v6_central_flare`: full chain in SimEnv;
- `test_flare_prod`: walk and MNIST central on a local deployment.

### Status after phase 1 (2026-12-07)

- Done as planned. Protocol 3: `Envelope{method, args, kwargs, image, package,
  version}`. A served round's result is `{"results": [...], "sites": [...]}`, and only
  the stand-in client reads it.
- A bridge node runs only sub-centrals. Anything else, including a `central` sent to
  the bridge org, fails before a Flare job starts, with an error that says to add
  `@onion.sub_central`. The central container runs plain `wrap_algorithm()`.
- Removed: `onion/reduce.py`, `onion/reducible.py`, `Mode`, the bridge-result
  helpers, flattening (entrypoint and `MockClient`), the controller's reduce path,
  `examples/mnist_reduce`, `echo.step` and `test/test_reduce.py`. The failing-round
  tests now use `walk` with a non-numeric `value`.
- `onion` now only exports `Envelope` and `sub_central`.
- Tests pass:
  - CI tests and lint;
  - `test_flare_job` (5 envelopes in one simulator job, 29 s);
  - full `test_mnist_v6_central_flare`;
  - `test_flare_prod`: walk takes 23 s for 2 rounds in one job; a failing round is
    reported; a method without a sub-central is refused before any job; the 3-round
    MNIST central uses 3 jobs.
  - `test_mnist_v6_central_flare --docker`: the full chain with docker on the sites,
    run with a sub-central for the first time.

## Phase 2: site selection in the stand-in client (P3)

Covers D13 and the "Org ↔ site mapping" item from the earlier plan. **Change from
P3:** `BridgeClient` now *inherits* from `AlgorithmClient` and overrides only what a
sub-central needs to drive the network below. Inherited calls go to the real v6
server and describe the **top** layer. We accept that for now and revisit it if it
causes problems.

- **Construction:** `AlgorithmClient(token, host, port, path)` decodes the token without
  verifying it and doesn't contact the server on init (to check). The bridge
  container has `TOKEN_FILE`, `HOST`, `PORT` and `API_PATH`, as `@algorithm_client`
  uses them. Tests use an unsigned dummy JWT.
- **Overridden:**
  - `task.create(input_, organizations, ...)`: one round, on the sites that
    `organizations` maps to;
  - `task.get`, `wait_for_results` and `result.from_task`: as now;
  - `organization.list()` / `organization.get(id)`: the Flare sites as pseudo-orgs
    `{"id", "name"}`.

  Everything else is inherited. The `_Unsupported` class goes.
- **Site list:**
  - the served job reports its sites: a new `onion.sites` app command, or the
    sites included in the job's first reply;
  - the simulator inbox gets the same thing as a file.
- **Pseudo-org ids:** stable over a bridge call: 1..n in sorted site-name order.
  These can collide with real top-layer org ids from inherited calls. That is a
  known limitation, to note in the docs.
- **Envelope:** `sites: list[str] | None` (None means all sites).
  - `task.create` maps ids to names and errors on an unknown id.
  - `OnionController` sends to `envelope.sites` (it already passes
    `targets=` to `send_model`) and errors if a named site isn't connected.
- **Tests:**
  - CI: `organization.list()`, a subset round, an unknown id, and an inherited call
    reaching the (mocked) top-layer client;
  - SimEnv: a sub-central that uses only one of two sites.

### Status after phase 2 (2026-12-07)

- `BridgeClient` is an `AlgorithmClient` (`onion/v6/sub_central.py`). It overrides
  `task.create`/`get`, `result.from_task`, `wait_for_results` and
  `organization.list`/`get`; everything else is inherited.
  - It is built from the container's `TOKEN_FILE`, `HOST`, `PORT` and `API_PATH`.
  - Without a server (no `HOST`), inherited calls raise a `RuntimeError` saying so.
    Without a token, it uses an unsigned placeholder token. Construction doesn't
    contact the server (checked).
  - Organization ids are 1..n in site-name order. `task.create` needs a non-empty
    `organizations` list of those ids, and an unknown id is an error that lists the
    sites. `task.get`/`result.from_task` for other ids go to the server.
- **Lower network:** `FlareBridge.rounds()` now yields the served job, which has
  `run(envelope)` and `sites()`.
  - The controller records `sample_clients()` once, when the job starts.
  - It reports the sites through a new `onion.sites` app command (deployments) or an
    inbox `sites.json` (simulator).
  - The job script protocol has a `{"sites": true}` request.
- **Envelope:** `sites: list[str] | None`, still protocol 3. The controller refuses
  names that aren't sites of the job.
- **Examples:** the top layer's org ids mean nothing below.
  - The MNIST `central` now uses `client.organization.list()` when
    `participating_orgs` isn't given, and `mnist_sub_central` overrides it to `None`.
  - `echo.walk_central` takes `org_ids` (default: all).
- **Test helper:** `onion.v6.mock.InProcessNetwork` is a pretend lower network for
  in-process tests.
- **Tests pass:**
  - CI tests and lint. They cover `organization.list()`, a subset, an unknown or
    missing id, and inherited calls reaching a stubbed server or failing without one.
  - `test_flare_job`: the job's sites, a one-site round, an unknown site.
  - Full `test_mnist_v6_central_flare`, including `walk` on one of two simulator
    sites.
  - `test_flare_prod`, including `walk` on site-2 only.

## Phase 3: v6-compatible allowlists (P6)

Covers S1 and S2. Replace `fnmatch` in `SiteConfig.check_allowed_image` with the
matching rules of a vantage6 node's `policies.allowed_algorithms`, so that a Flare
site admin can copy entries from a v6 node config.

- First read the vantage6-node 4.15.3 source (`DockerManager.is_docker_image_allowed`
  and its helpers; the node package isn't in our venv) and copy its rules exactly:
  - which entries count as a regex and which as an exact string;
  - `match` or `fullmatch`;
  - how tags and digests are handled.

  Then pin these rules in a test that uses examples from the v6 docs.
- `allowed_images` keeps its name. Its entries are now in v6 format. There is no
  `fnmatch` fallback: nobody uses Onion yet, so the change is announced in the
  README and the module docs.
- Put the matcher in one function, which phase 4 reuses for `allowed_packages`.

Check: `test_executor` and `test_docker_executor` use the new patterns.

### Status after phase 3 (2026-12-07)

- `onion/allowlist.py` follows the rules of vantage6-node 4.15.3's
  `DockerManager.is_docker_image_allowed`, read from the vantage6-node 4.15.3 wheel:
  - An entry with any of `* \ ? $ ^ [ ] ( ) { } | +` is a regex, applied with
    `re.match` (anchored at the start only, as in vantage6).
  - Any other entry is an image name. It allows that exact image, or if it has no
    tag, any tag or digest of it. Image names are parsed with docker-py 7.1.0, as
    vantage6 does (declared in the `nvflare` group; vantage6 itself can't be imported
    there, and `DockerManager` needs a whole node). A CI test checks it against
    vantage6's `get_image_name_wo_tag`.
- **Differences from a vantage6 node, all fail-closed:**
  - No registry digest comparison. A vantage6 node allows `img@sha256:X` for an entry
    `img:1.0` if their registry digests are equal; Onion doesn't.
  - An empty list allows nothing.
  - Invalid regexes are a config error. That includes the old fnmatch-style `"*"`;
    `".*"` allows anything.
- `SiteConfig` validates `allowed_images` on load and uses `image_allowed`;
  `fnmatch` is gone. `name_allowed` (same format, exact names) is ready for phase 4's
  `allowed_packages`.
- Tests pass:
  - new `test_allowlist` (in CI);
  - CI tests and lint;
  - `test_docker_executor` and `test_mnist_v6_central_flare --docker`, with configs
    now in v6 format (`onion-mnist`, `^onion-echo:dev$`).

## Phase 4: runner hardening (P7)

Covers S6. **Change from P7:** no Apptainer/Podman runner for now.

- **Docker becomes the default runner.** A site with no config file can't run
  anything. Today `load_site_config` returns a python runner with any package
  allowed.
- **`allowed_packages` becomes required for the python runner** (default-deny, as
  with `allowed_images`). It uses the phase 3 pattern format; `[".*"]` allows any
  package, but only if the site writes that explicitly.
- **Simulator and tests:** the sim job and the test configs set `"runner":
  "python"` and an explicit `allowed_packages`.
- **Errors:** a missing or incomplete config gives a clear error in the round's
  `errors` that names the site and says what to add.

Check: every test that runs sites (sim, POC, docker) passes with explicit configs.
One test shows that a site without a config refuses to run anything.

### Status after phase 4 (2026-12-07)

- **Docker is the default runner.**
- **A site opts in explicitly.** Without `ONION_SITE_CONFIG`, `load_site_config`
  raises an error that says what to set.
  - The executor already turned a config error into a per-round error. It now reads
    `invalid site config for <site>: ...` on every round, so the bridge sees which
    site to fix.
- **`allowed_packages` is required for the python runner.** It uses
  `onion.allowlist.name_allowed`: exact names, or regexes matched at the start.
  `[".*"]` allows anything. Both allowlists are validated on load.
- **Configs:** the test configs now set `"runner": "python"` and
  `"allowed_packages"` (`["^examples\\."]` or the exact packages). The simulator has
  no built-in config: the bridge's `ONION_SITE_CONFIG` is what the simulated sites
  use, as before.
- **Tests pass:**
  - CI tests (new `test_opt_in`: defaults, missing allowlists, package patterns, no
    config file) and lint;
  - `test_flare_job`, which also runs a job whose sites have no config: every round
    fails, naming both sites and `ONION_SITE_CONFIG`;
  - full `test_mnist_v6_central_flare`, plus `--docker`;
  - `test_flare_prod`;
  - `test_docker_executor`.

## v6 → v6 bridge (2026-12-08)

For testing, a bridge node can run its sub-central's rounds on a lower **vantage6**
network instead of Flare. Phases, decisions and status notes are in
`plan_v6_bridge.md`. In short:
- the entrypoint picks the bridge from the node's settings
  (`onion.bridge.bridge_from_env`; `ONION_FLARE_*` or `ONION_V6_*`, not both);
- mixed sub-networks: the choice is per node, so one top-level collaboration can have
  a v6 bridge org and a Flare bridge org side by side (`test_mnist_v6_central_mixed`;
  `--fast` in CI). A Flower sub-network later is one more bridge kind
  (`onion/bridge/flower.py`: a subclass of `onion.bridge.Bridge` with `configured`,
  plus an entry in `bridge_from_env`; see `plan_bridge_interface.md`); nothing else
  needs to change;
- `onion/bridge/v6.py` (`V6Bridge`, `V6Network`): each round is one task on the
  lower server, as a user of it;
- the image includes `vantage6-client`;
- tests:
  - `test_v6_bridge` and `test_mnist_v6_central_v6` run in CI, against a fake lower
    server (`FakeUserClient`);
  - `test_v6_prod` is the manual test on two real servers. Not run yet.

## Backlog

Each item is described in `archive/concern_review_response.md`.

- **P2:** real deployment run: a v6 4 bridge node over a multi-host Flare network
  with docker sites. Run `test.test_flare_prod --docker` on POC first.
- **P4:** Onion base images, one per lower platform version.
- **P5:** non-admin bridge kit, no BYOC, with the executor installed on the sites.
- **P8:** container limits: `docker.timeout`, named containers killed on abort,
  and documented `--memory`/`--cpus`.
- **P9:** per-site `error_log_lines`.
- **Later:** the reverse direction (Flare on top, v6 below).

## What the user ends up changing (after phase 1)

- **Algorithm developer:**
  - the Dockerfile (install Onion and its nvflare venv, and the `CMD`);
  - `@onion.sub_central(central)` on `local`.
- **v6 bridge node admin:** `ONION_FLARE_*` settings and a Flare startup kit, or
  (v6 → v6) `ONION_V6_*` settings with a user on the lower vantage6 server.
- **Flare site admin:** a site config with `runner`, an allowlist (in v6 format
  after phase 3) and data.
