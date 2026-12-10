# Review follow-ups (2026-12-07)

Open points from a codebase review, focused on conciseness, with some security and
functionality notes. Items 1–4 of the review are already done: `.dockerignore`,
`image_from_token`, `make_envelope`, and the duplicate sub-central check.
Each item: what, where, suggested change. Decide per item.

## Conciseness / simplification

### ~~A. Inline envelopes and results in the bridge ↔ job-script protocol~~
~~`onion/bridge/flare.py` (`ServedJobScript.run`), `onion/flare/serve.py` (`serve`).
Today: the bridge writes an envelope file, the job script reads it, the simulator path
writes it again as an inbox file, and the result comes back through an output file
read by the bridge. Suggest putting the envelope dict in the stdin request and the
result in the reply line: `{"envelope": {...}}` → `{"ok": true, "result": {...}}`.
This drops the temp dir, the counter and the file paths in `ServedJobScript`, plus the
`"output"` handling in `serve()`. JSON lines of a few MB (model weights) are fine.~~
Resolved (2026-12-10): requests carry the envelope dict, replies the result; the temp
dir, counter and output files are gone.

### ~~B. Untangle `job.py` ↔ `serve.py`~~
~~`serve.py` imports `bridge_result` and `default_username` from `job.py` lazily, and
`job.py` imports `serve`. Move both helpers into `serve.py`; `job.py` becomes argparse
only. The `--env prod needs --startup_kit` check exists in both `FlareBridge.__init__`
and `job.py`; keep one.~~
Resolved (2026-12-10): both helpers are in `serve.py`; only `FlareBridge.__init__`
checks for the startup kit.

### ~~C. Simpler inbox bookkeeping in the controller~~
~~`onion/flare/controller.py`. In inbox mode, round ids stay in `_rounds` forever so the
same envelope file isn't picked up twice, which forces the special case in `_prune`.
Renaming or deleting `<id>.envelope.json` when it's picked up removes the need for
`_rounds` in inbox mode, and `_prune` then only covers app-command mode.
`_write_output` / `OUTPUT_FILE` (`onion_output.json`) is never read by anything: remove.~~
Resolved (2026-12-10): the controller deletes envelope files when it picks them up;
`_prune` drops old rounds in both modes; `_write_output`/`OUTPUT_FILE` are gone.

### ~~D. Site list cached and sorted three times~~
~~The controller sorts it, `ServedJobScript.sites()` caches it, and `BridgeClient.sites()`
caches and sorts again. Keep only the `BridgeClient` cache.~~
Resolved (2026-12-10): only `BridgeClient.sites()` caches and sorts; `Bridge.sites()`
returns the names in any order (controller, `ServedJobScript` and `V6Network` no longer
sort or cache).

### ~~E. `sub_central` decorator wraps for no reason~~
~~`onion/sub_central.py:50-57`: the wrapper only calls `fn`. Setting the attribute on
`fn` and returning it does the same. The `callable` / `isinstance` checks on the
decorator arguments are also more defence than needed.~~
Resolved (2026-12-10): the decorator sets the attribute on `fn` and returns it; no
argument checks.

### F. Small items
- ~~`Envelope.from_dict`: the unknown-field check repeats what `cls(**d)` already raises
  (as a `TypeError`). Keep it only for the `ValueError` type.~~ Resolved (2026-12-10):
  removed; unknown fields now raise `TypeError`.
- ~~`FlareBridge.rounds()` checks `configured` again; its only caller already checked.~~
  Resolved (2026-12-10): `rounds()` is gone (`Bridge` base class).
- ~~`allowlist.REGEX_CHARS`: `r"\."` can never matter because `"\\"` is already listed.~~
  Resolved (2026-12-10): removed.
- ~~`entrypoint.main()`: the comment says a bridge node "only bridges", but with no
  `method` it falls back to `wrap_algorithm()`. Make the code or the comment match.~~
  Resolved (2026-12-10): a bridge node always runs the bridge; a task without a method
  fails there (`run_sub_central`: "task input has no method").
- ~~`examples/mnist/model.py`: `get_model(config)` is a pass-through that ignores
  `config`; `models.py` / `model.py` could be one module.~~ Resolved (2026-12-10):
  `base_NN` is in `model.py`, `get_model` and `models.py` are gone.
- `examples/mnist/serialization.encode_config` is only used by `experiments/`. Decide
  together with `experiments/flare_top/` below: if that goes, remove this too.

## Dead / stale code and files
- ~~`onion/bridge/v6.py` (`connect_from_env`, `run_on_v6`): only mentioned in
  docstrings, never called or tested. Delete it, or mark it as unfinished.~~
  Resolved (2026-12-08): rewritten as the v6 → v6 bridge (`V6Bridge`, `V6Network`),
  wired into the entrypoint and tested; see `plan_v6_bridge.md`.
- `experiments/flare_top/`: broken. It refers to a `client.py` that doesn't exist and
  has unused imports.
- `model.pt`, `config.json` (keys like `network_depth`, `encryption`) at the repo root:
  not referenced by anything.
- ~~`.env.example` documents `ONION_NVFLARE_ENV` as the bridge's nvflare env; the code
  reads `ONION_NVFLARE_PYTHON` (the tests use `ONION_NVFLARE_ENV`).~~ Resolved
  (2026-12-08): `.env.example` and the README now say `ONION_NVFLARE_ENV` is for the
  tests and the bridge uses `ONION_NVFLARE_PYTHON`.
- `.gitignore` mentions `deploy/nvflare-env/install.sh`, which doesn't exist.
- `pyproject.toml`: the description is "Add your description here";
  `vantage6-algorithm-store` is probably not needed; `kagglehub` (via the `examples`
  extra) ends up in the example image (`Dockerfile.example`; no longer in the base
  image).
- ~~`Dockerfile`: commented-out TensorFlow env lines.~~ Resolved (2026-12-10).

## Tests
Each test file has its own runner (`expect()` copied three times, `__main__` blocks,
argparse at import time in `test_bridge.py`, a `--fast` flag). With pytest:
`pytest.raises` replaces `expect`, markers for the nvflare/docker tests replace
`--fast`, and CI becomes a single `pytest -m "not flare"`. A new test can then no
longer silently not run because it was left out of the `__main__` block.

## Security / hardening
- **CI permissions**: `permissions: packages: write` is set for the whole workflow,
  so the lint/test job (which runs on pull requests) gets it too. Move it under
  `build-and-push`.
- **Docker runner** (`onion/flare/executor.py`, `docker_command`): add
  `--security-opt no-new-privileges`, `--cap-drop ALL` and memory/pids limits as
  defaults (overridable via `docker.args`). A vantage6 node doesn't set these either.
- **Logs leave the site**: on failure, the last 20 lines of the algorithm log go to
  the Flare server and up to the bridge (`run_envelope`). This matches vantage6, which
  ships logs to its server, but site admins should know.
- **Trust model**: anyone who can send app commands to the Onion Flare job can submit
  any envelope; the site allowlist is the only gate. Say so in the docs.

## Functional edge cases
- Duplicate database labels are only rejected by the docker runner
  (`container_databases`). Moving the check into `SiteConfig.__post_init__` covers
  the python runner too.
- `{**mounts, **site.mounts}` in `docker_command`: an entry in `site.mounts` on the
  same host path as a database silently overrides the database mount, so the
  database URI points to the wrong container path.
