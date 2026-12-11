# Onion: open items

What is still open from the earlier plans and reviews (2026-12-10). Their background
and the finished work are in [`archive/HISTORY.md`](archive/HISTORY.md): the P items
in part 4 ("Next phases") and part 6 ("Backlog"), the review items in part 8.

## Backlog (P items)

- **P2. Real deployment run:** a vantage6 4 bridge node over a multi-host Flare
  deployment with docker sites. Verify how `ONION_FLARE_*` and the startup kit reach
  the container, network access to the Flare admin port, and the token's `image`
  claim (a digest must survive unchanged). Run `test.test_flare_prod` on POC first.
- **P4. Onion base images, one per lower platform version.** Partly done: there is
  one base image (`Dockerfile`, tag `base/vX.Y.Z` → `ghcr.io/<repo>/base`).
- **P5. Non-admin bridge kit, no BYOC:** the executor installed on the sites as a
  module and the envelope sent outside `custom/`, so sites can refuse BYOC and the
  bridge uses a `lead` kit.
- **P8. Container limits:** per-site `docker.timeout`; containers killed on timeout and
  on Flare job abort; documented resource limits.
- **P9 (low priority). Per-site `error_log_lines`:** lets a site limit how much of its
  algorithm log goes up.
- **Later:** the reverse direction (Flare on top, v6 below).

## Dead / stale code and files


- `model.pt`, `config.json` (keys like `network_depth`, `encryption`) at the repo root:
  not referenced by anything.
- `.gitignore` mentions `deploy/nvflare-env/install.sh`, which doesn't exist.
- `pyproject.toml`: the description is "Add your description here";
  `vantage6-algorithm-store` is probably not needed.

## Tests

Each test file has its own runner (`expect()` copied three times, `__main__` blocks,
argparse at import time in `test_bridge.py`, a `--fast` flag). With pytest:
`pytest.raises` replaces `expect`, markers for the nvflare/docker tests replace
`--fast`, and CI becomes a single `pytest -m "not flare"`. A new test can then no
longer silently not run because it was left out of the `__main__` block. See also
`test_audit.md`.

## Security / hardening

- **Docker runner** (`onion/flare/executor.py`, `docker_command`): add
  `--security-opt no-new-privileges`, `--cap-drop ALL` and memory/pids limits as
  defaults (overridable via `docker.args`). A vantage6 node doesn't set these either.
- **Logs leave the site:** on failure, the last 20 lines of the algorithm log go to
  the Flare server and up to the bridge (`run_envelope`). This matches vantage6, which
  ships logs to its server, but site admins should know.
- **Trust model:** anyone who can send app commands to the Onion Flare job can submit
  any envelope; the site allowlist is the only gate. Say so in the docs.

## Functional edge cases

- Duplicate database labels are only rejected by the docker runner
  (`container_databases`). Moving the check into `SiteConfig.__post_init__` covers
  the python runner too.
- `{**mounts, **site.mounts}` in `docker_command`: an entry in `site.mounts` on the
  same host path as a database silently overrides the database mount, so the
  database URI points to the wrong container path.
