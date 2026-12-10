# Test audit (2026-12-08)

A critical look at the tests: what is outdated or redundant, what is out of sync, and
what is missing. Nothing has been changed yet; decide per item.

State at the time of the audit: the 9 tests CI runs all pass locally (~40 s in all).
The manual ones (Flare simulator, Flare POC, docker, real servers) were not run.

## 1. Outdated or no longer needed

### a. `test_mnist_v6_central_flare.test_fake_sub_central_bridge`: redundant, misleading name
The only part of that file that runs in CI (`--fast`), but it involves no Flare at all:
it runs the sub-central on `InProcessNetwork` in the test process.
`test_mnist_v6_central_mixed.test_mixed_mnist_fast` runs that same in-process bridge
next to a v6 bridge, so it covers everything this test does. A green "central_flare"
check in CI suggests Flare was tested when it wasn't.

Suggestion: remove it, take `test_mnist_v6_central_flare --fast` out of CI, and leave
that file Flare-only.

### b. `test_mnist_v6_central_v6`: covered by `test_mixed_mnist_fast`
Both run the MNIST chain with a v6 bridge over `FakeUserClient` with 2 lower orgs and
the same checks. The mixed test also imports its constants from this file and from the
Flare file, so the three chain tests depend on each other.

Suggestion: fold it into the mixed test (move `LOWER_ORGS` and `lower_env` into
`test/mnist_chain.py`), or keep it on purpose as the simplest v6-only case. Together
with (a), CI would run the MNIST chain once instead of three times. The gain is less
maintenance, not speed.

### c. Leftover protocol-history cases in `test_protocol.test_validation`
The `version: 2` case and the `mode: "reduce"` case ("gone in version 3") test the
same rules as the `999` and `bogus` cases next to them. They describe how the protocol
evolved, not how it should behave now.

Suggestion: drop them, or keep one with a comment that doesn't refer to reduce mode.

### d. `test_mnist_v6_central_flare.test_site_subset` and `test_bridge_error`: overlap
Echo tests in an MNIST-named file. Site subsets and error reporting are already covered
by `test_flare_job` (real served job), `test_bridge` (entrypoint with a fake job) and
`test_flare_prod` (entrypoint plus real Flare). What they add is "entrypoint + `job.py`
+ SimEnv together", which `test_flare_prod` also does. Each costs a simulator start.

Suggestion (low priority): move them into `test_flare_job`, or accept the overlap.

### e. Small duplicates
- `test_docker_executor.test_isolation_and_errors` repeats two config checks from
  `test_executor.test_opt_in` (`SiteConfig(runner="docker")` and
  `allowed_images=["*"]`). They don't need docker, so they belong only in the latter.
- `expect()` is copied into 3 files, and `test_v6_bridge` imports it from
  `test_bridge`.

## 2. Out of sync (fix, not add)

- **Pre-commit `ci-mock-test` hook has drifted from CI.** It runs 4 of the 9 CI tests
  and skips `test_allowlist`, `test_bridge`, `test_v6_bridge`,
  `test_mnist_v6_central_v6` and `test_mnist_v6_central_mixed`, while its comment says
  it mirrors CI exactly.
- **`PLAN.md` P2 says to run `test.test_flare_prod --docker`**, but that flag doesn't
  exist (`--docker` exists only in `test_mnist_v6_central_flare`).
- **`review_followups.md` mentions "argparse at import time in `test_bridge.py`"**,
  which is no longer the case. Its pytest point still applies: a test function only
  runs if someone also adds it to the file's `__main__` block. Nothing is missing
  right now (checked), but nothing prevents it.

## 3. Proposed additions, with reasons

In rough order of value.

### 1. `@onion.sub_central` stacked on `@data(...)`
This is the pattern the decorator's docstring shows (`@onion.sub_central(central)` over
`@data(1) def local(df, ...)`), and no test or example uses it:
- echo's `walk` has no `@data`; `mnist_sub_central` uses `DATA_PATH`, not a database;
- `FakeUserClient`'s `wrapped_in_data_decorator` branch never runs;
- if `functools.wraps` stops carrying over `@data`'s markers, every real algorithm
  breaks on regular nodes and every test still passes.

Proposal: add a small `@data` + sub-central function to `examples.echo`. Test it on a
regular node (`run_as_node` with database env vars), on a v6 bridge
(`FakeUserClient`) and through the executor.

### 2. Run the Flare side in CI, at least `test_flare_job`
`onion/flare/controller.py`, `serve.py`, `job.py` and the executor's Flare loop only
run when someone starts them by hand, so a regression there (or an nvflare change)
goes unnoticed. Cost: a second venv (`UV_PROJECT_ENVIRONMENT=.venv-nvf uv sync --group
nvflare`) plus about 1 minute. Could be a separate job, or nightly if too slow per PR.

### 3. Build the Docker image in CI on PRs (no push) and run `test_docker_executor`
The Dockerfile, including the `/opt/onion-nvf` venv, is only built on release tags, so
a broken image shows up at release time, and the docker runner (the production path)
is never tested automatically. GitHub runners have docker.

### 4. Check that the fake v6 server matches the real one
All v6 → v6 tests run against `FakeUserClient`, which assumes things about vantage6
4.15's endpoints and data shapes: `task/{id}/status`, results linking to their `run`,
pagination, decryption. `test_v6_prod` hasn't been run yet. If the fake is wrong, CI
stays green and production fails.

Proposal: make `test_v6_prod` run against a local `v6 dev` demo network, so the fake
is checked at least once (manual or nightly; needs docker).

### 5. The v6 bridge through the real entrypoint
For a v6 bridge node, `test_bridge` only checks the "configured as both kinds" error.
Nothing runs `entrypoint.run_bridge` → `V6Bridge.rounds()` → `V6Network`, so the
decoding of base32-encoded `ONION_V6_*` variables and the image taken from the token
are untested for v6 (the Flare path has this test).

Proposal: call `run_bridge` in-process with `V6Bridge.connect` patched to return a
`FakeUserClient`.

### 6. Flare safety timeouts
`ONION_FLARE_IDLE_TIMEOUT` (the job ends if the bridge dies) and `ONION_FLARE_TIMEOUT`
(a silent site gives "no reply (timed out?)") have no test. The idle timeout is the
only cleanup if a bridge crashes on a deployment.

Proposal: in `test_flare_job`, start a job with a short idle timeout, send nothing,
and check that it ends on its own.

### 7. Small unit gaps (cheap, no platforms needed)
- `Envelope.sites` validation (empty list, not a list) and a `dump`/`load` round trip.
- `container_databases`: mount mapping and duplicate labels. Plain logic, but only
  runs in the docker test.
- The `site.mounts` vs database-mount clash from `review_followups.md`, as a test that
  fails today.
- `examples/mnist/average.py` with known numbers: every chain test relies on FedAvg,
  but none checks the averaged values.

### 8. Switch to pytest (already in `review_followups.md`)
`pytest.raises` instead of `expect`; markers (`flare`, `docker`, `prod`) instead of
`--fast` and `--docker`. CI becomes `pytest -m "not flare and not docker"`, the
pre-commit hook can run the same command, and the drift in section 2 goes away. Best
done before or together with the other additions, so new tests go straight into the
new layout.

## Suggested order

1. Clean-up: 1a, 1c, 1e and section 2.
2. Additions 3.1 (`@data` + sub-central) and 3.8 (pytest).
3. Decide separately on the CI additions (3.2, 3.3), since they make CI slower.
