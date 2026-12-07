# Onion concerns: responses to the review

Each point from `concern_review.md` (numbered as in PLAN.md's "Concerns to review") is
handled one of three ways:

- **Direct action**: a small change to make now.
- **Response**: an answer to a question in the review.
- **Plan**: to-do work for a later phase, collected at the end ("Next phases").

Some points get both a response and a plan item.

## Security

### S1. Flare admin kit in the bridge container / Flare's allowlist: Response + Plan

Flare's own allowlist is its **federated authorization**. Each site has a
`local/authorization.json` that maps roles to rights, such as `submit_job`,
`manage_job` and `byoc` (bring your own code). A site can also add **custom security
handlers**: components that listen for `AUTHORIZE_COMMAND_CHECK` and can refuse a
job based on its metadata. In 2.9.1 this lives in
`nvflare/private/fed/utils/app_authz.py` and `.../server/site_security.py`.

These rules decide *who* may submit and *whether* a job may bring its own code. They
don't decide *which* code or image runs. Flare has no notion of "image X is allowed".
Its fit for Onion is the mitigation the concern already names: a non-admin (`lead`)
kit for the bridge, and sites that refuse BYOC. That removes the admin kit risk but
needs the executor installed on the sites instead of shipped in `custom/` (Plan P5).

You can still have both sides see the same "package". The envelope's image is exactly
the string the vantage6 bridge node checked before it started the container. So if
Onion's site allowlist used **the same format as a vantage6 node's
`policies.allowed_algorithms`** (regular expressions), a Flare site admin could copy
the relevant entries from a v6 node's config and both would allow exactly the same
images. Today Onion uses `fnmatch`, which has the pitfalls listed in S2. Plan P6.

### S2. Tags vs digests: Response

Agreed: tag-based allowlisting is a node admin's choice, and vantage6 allows it too.
Onion adds no new risk there. The only Onion-specific issue in S2 is the `fnmatch`
pitfall (`*` matching `/` and `.`), which goes away with the v6-compatible pattern
format (P6). I'll trim this concern to that.

### S3. Error text travels up: Response + small Plan item

It's not only `print(data)`. Exception messages often contain data values, and
`wrap_algorithm` logs the whole traceback. Some examples:
- pandas `KeyError: 'John Doe'`
- `ValueError: could not convert string to float: '1985-03-02'`
- a failing `assert x > 0, x`

A careful developer can avoid these, but they come from libraries, not from code the
developer wrote.

It isn't new with Onion either: a vantage6 4 node already sends an algorithm's log to
the v6 server along with its run. What Onion changes is *whose* log goes up: a Flare
site's log ends up on a vantage6 server that the site's admin never agreed to. A
cheap fix is a per-site `error_log_lines` setting (default 20; 0 sends only "failed,
exit code N"). Plan P9, low priority.

### S4. Passthrough exposes per-site results: Plan

Agreed: drop passthrough and reduce, and always use a user-defined sub-central (P1).
A user who wants passthrough writes a sub-central that returns the per-site results.
That code is then in the image the nodes allowed, so they've accepted that outcome.

### S5. Unverified token claim / when is `allowed_images` checked: Response

The order is:
1. The **v6 bridge node** checks its own allowed algorithms before it starts the
   bridge container at all.
2. The **bridge container** reads the image from the token (`image_from_token`, or
   `ONION_IMAGE`) and puts it in the envelope.
3. **Each Flare site** checks `allowed_images` against the envelope's image before
   `docker run` (`onion/flare/executor.py:146`). An image that isn't allowed never
   starts.

So the check comes *after* the image is read, at the site, which is the behaviour you
describe as expected: the site's config blocks images it doesn't allow. One nuance
makes this the right place: the code that builds the envelope is the *user's image
itself* (Onion runs inside it). A malicious image could put any image name in the
envelope, whatever its token says. The site's check doesn't depend on that, so no
v6 allowlist needs to be pulled in. P6 only makes both lists share a format.

### S6. Docker access on Flare clients / dockerless mode: Response + Plan

Yes, the dockerless mode still exists. The `python` runner is a per-site
`"runner": "python"` setting, and it is still **the default**. It runs
`wrap_algorithm()` in the site's own interpreter. The costs:
- The algorithm package and its dependencies must be installed on the site, so the
  site isn't running "the image" anymore.
- There's no isolation (filesystem or network).
- `allowed_packages` is optional and means "any package" when it's left out.

It's usable as a fallback but needs hardening before production use (P7):
- Make `docker` the default runner.
- Make `allowed_packages` required for the python runner (default-deny, like
  `allowed_images`).

A middle option worth checking, also P7: an **Apptainer/Podman runner**. Both run the
same image without a root daemon, and Apptainer is often available on HPC systems
where docker isn't.

### S7. Container limits: Response + Plan

Agreed that vantage6 4 sets no limits by default either. On Flare sites, though,
Onion's docker runner is in charge, so it's cheap to do better (P8):
- A per-site `docker.timeout` (kill the container after N seconds).
- Named containers (`--name onion-<job>-<site>`), killed when the Flare job is
  aborted or times out, so a hanging container doesn't outlive its job.
- Documented `--memory`/`--cpus` examples in `docker.args`.

v6 images have no v6 installation inside Flare, but that isn't a problem here: the
limits come from the docker command line, not from inside the image.

### S8. Run dir permissions: Response + Direct action

This turns out to be already mitigated; the concern overstates it. The `0o733` run dir
is created *inside* a `tempfile.TemporaryDirectory`, which is `0o700` and owned by
the Flare client user (checked). Other local users can't enter that parent, so they
can't read or write the run dir whatever its own mode. The docker daemon (root) does
the bind mount, so the container only needs the run dir's own permissions.

**Action:** correct S8's text in PLAN.md, and add a comment at
`onion/flare/executor.py:153` saying that the private parent directory is what keeps
other users out. Optionally, for your "next to the node" idea: put run dirs under the
Flare client's workspace instead of the system temp dir (`workdir=` already exists,
just not wired to a site setting). Not needed for safety.

### S9. Custom reducers on the Flare server: Response

Flare's allowlist doesn't cover this. Reducers are functions that Onion's controller
imports inside the server process, and Flare's BYOC check only looks at the job's
`custom/` folder. `ONION_ALLOWED_REDUCERS` is the only gate. Agreed that a reducer an
admin explicitly allowed is fine. The point goes away entirely when reduce mode is
dropped (P1), so no separate work is needed.

## Deployment

### D1. Not run against a real vantage6 node: Plan
Planned for later (P2).

### D2. vantage6 4 node config, unverified: Plan
Verify during the real v6 node run (P2). The checklist is in P2.

### D3. Every image carries the nvflare venv: Plan
An Onion base image (P4). To keep it from growing with every new platform, build
**one base image variant per lower platform** (e.g. `onion-base:4.15-nvflare2.9`)
rather than one image with every platform's venv. A user picks the variant that
matches the network below their bridge nodes.

### D4. Flare sites need Onion installed: no action
Fine as is.

### D5. torch and kagglehub are core dependencies: Direct action
- Move `torch` and `kagglehub` from `[project] dependencies` to
  `[project.optional-dependencies] examples`.
- The `[tool.uv.sources]` torch CPU index entry stays.
- Then update the callers:
  - **Dockerfile:** `uv export --frozen --extra examples ...`. The example image
    needs them.
  - **CI:** `uv sync --frozen --group vantage6 --group dev --extra examples`, which
    then also covers the `--with kagglehub` line.
  - Regenerate `uv.lock`.
  - **README:** add a line saying the MNIST examples need `onion[examples]`.

### D6. One Flare job per top-level round: no action
Acceptable limitation, grounded in Flare's own job model.

### D7. Flattening drops the org ↔ result mapping: Plan
Resolved by dropping flatten/passthrough/reduce (P1). That's the next development step.

### D8. Docker on the Flare simulator only: Plan
As with D1: the multi-host docker test is part of the real deployment run (P2).
`test.test_flare_prod --docker` on POC would be a cheap step before that (P2).

### D9. Reduce is pure Python on JSON: no action
Resolved by P1. It becomes the user's concern: their sub-central uses whatever its
image has (numpy, torch).

### D10. Reduce usability: Response
Yes, this is specifically about `@onion.reducible`'s reducers: the built-in
`fedavg`/`total`/`per_site`, plus `"module:function"` refs the server allowed. It does
duplicate the sub-central, with **one property that would be lost** when it's dropped:
- **Reduce:** runs on the Flare server, so per-site results never leave the Flare
  network.
- **Sub-central:** sees the per-site results in the bridge container, on the v6
  bridge node.

The bridge node belongs to the network below too: it holds a Flare kit. So it's
probably acceptable, but a Flare network that requires "no per-site result leaves
our server" would lose its only option. Worth a conscious yes when doing P1. If it's
ever needed again, it could come back as a sub-central helper that asks the Flare
server to reduce, without a separate decorator mode.

### D11. Protocol version 2 is incompatible with 1: no action
Fine, since nobody uses it yet. P1 will bump it again (to 3) anyway.

### D12. nvflare pinned twice, venv not locked: Direct action
Remove `deploy/nvflare-env/` (including its stale `build/` and `egg-info/`) and build
the nvflare venv from the main `pyproject.toml`/`uv.lock`. The main pyproject already
has the `nvflare` dependency group, declared as conflicting with `vantage6`, so
nothing new is needed there:
- Pin `nvflare==2.9.1` in the `nvflare` group (now `>=2.9.1`).
- Replace `install.sh` with a step that exports the group from the lock file and
  installs it:
  ```sh
  uv export --frozen --only-group nvflare --no-emit-project --no-hashes -o /tmp/nvf.txt
  uv venv /opt/onion-nvf && uv pip install --python /opt/onion-nvf/bin/python -r /tmp/nvf.txt
  uv pip install --python /opt/onion-nvf/bin/python --no-deps /app
  ```
  Either inline it in the Dockerfile or keep it as a small script, e.g.
  `scripts/install-nvflare-env.sh`. This also fixes "transitive deps aren't locked":
  the nvflare venv is then exactly the locked `nvflare` group.
  - Trade-off: this needs uv. The current script's pip-only fallback goes, unless we
    commit the exported requirements file.
- Update the references: Dockerfile line 32, README (lines 63, 107, 215),
  `onion/bridge/flare.py` (lines 19, 38), PLAN.md.
- While in the Dockerfile: its last comment still mentions `ONION_BRIDGE_URL` (the
  phase 0 bridge agent). Fix it.

### D13. Sub-central details: Response + Plan

`BridgeClient` doesn't inherit from `AlgorithmClient`. It's a standalone stand-in that
gets passed in through `mock_client=`, so there are no inherited functions to fall
back on. That's deliberate. Inheriting would *work* for the other calls: the bridge
container has a real token, so `client.organization.list()` would get an answer from
the v6 server. But that answer describes the **top** layer: its collaboration, its
orgs, its runs. A sub-central would then pick organizations that aren't below it, or
read results of the wrong layer. So the unsupported calls fail loudly instead of
quietly giving the wrong layer's answer.

Site picking goes on the agenda (P3). It needs:
- `organization.list()` on the stand-in to return the Flare sites as pseudo-orgs
  (stable ids ↔ site names).
- `task.create(organizations=[...])` mapped to site names in the envelope.
- The controller sending only to those sites.

The same mapping could then also serve the top layer.

## Next phases (to-do list for PLAN.md)

- **P1. Sub-central only (next step).** Drop passthrough, flattening and reduce. A
  bridge node always runs the method's sub-central and errors clearly if there isn't
  one.
  - Remove: `install_flattening`, `Mode.PASSTHROUGH`/`REDUCE` and the controller's
    reduce path, `onion/reducible.py`, `onion/reduce.py`, `ONION_ALLOWED_REDUCERS`,
    `examples/mnist_reduce`, `echo.step`, and the related tests.
  - The envelope becomes "run this method on these sites" (protocol 3).
  - Decide first: D10's "per-site results never leave the Flare server" property.
  - Covers S4, S9, D7, D9, D10.
  - "What the user ends up changing" becomes: the Dockerfile plus
    `@onion.sub_central` on `local`.
- **P2. Real deployment run.** A real vantage6 4 bridge node over a multi-host Flare
  deployment with docker sites. Verify:
  - how `ONION_FLARE_*` reaches the container (`algorithm_env`?);
  - how the kit gets in;
  - network access to the Flare admin port;
  - the token's `image` claim location, and that a digest survives unchanged.

  Do `test.test_flare_prod --docker` on POC first. Covers D1, D2, D8.
- **P3. Site selection in the stand-in client.** `organization.list()` returns the
  sites; `organizations=` maps to sites; the controller supports a subset of sites.
  Covers D13 and the "Org ↔ site mapping" item under Later.
- **P4. Onion base image(s).** One variant per lower platform/version; users change
  only `FROM` and `CMD`. Covers D3.
- **P5. Non-admin bridge kit, no BYOC.** Install the executor on the sites as a module
  and send the envelope outside `custom/`, so sites can refuse BYOC and the bridge
  uses a `lead` kit. Covers S1.
- **P6. v6-compatible image allowlist.** Use the same regex format as a vantage6
  node's `policies.allowed_algorithms`, so admins can copy entries and the `fnmatch`
  pitfalls disappear. Covers S1, S2.
- **P7. Runner hardening.** Make `docker` the default; make `allowed_packages`
  required for the python runner; consider an Apptainer/Podman runner. Covers S6.
- **P8. Container limits.** Per-site `docker.timeout`; named containers killed on
  timeout and on Flare job abort; document resource limits. Covers S7.
- **P9 (low priority). Per-site `error_log_lines`.** Lets a site limit how much of its
  algorithm log goes up. Covers S3.
