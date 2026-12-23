# Shared memory service

A Rust HTTP service that owns the memory database. It is the only writer and the only recall renderer, and it keeps the read-only mirror. It runs under systemd at **127.0.0.1:8787**. SQLite is bundled, so the same source builds on a 64-bit Raspberry Pi. `client.py` (`agent-memory-client`, standard library only) talks to it over HTTP.

## Build and test

```sh
cargo test --locked --manifest-path service/Cargo.toml
cargo clippy --locked --manifest-path service/Cargo.toml --all-targets -- -D warnings
cargo build --release --locked --manifest-path service/Cargo.toml
python3 -m unittest -v test_memory.py service/tests/test_client.py service/tests/test_install.py service/tests/test_scripts.py service/tests/test_updates.py
```

The Python suites start the release binary on a temporary store through `service/tests/harness.py`. They never touch the live store, `~/.config/agent-memory` or the running service.

## Install

```sh
service/target/release/agent-memory-server init --database PATH   # first install only, after the build, unless the database exists
python3 service/install-user.py --database PATH   # first install only; later runs read it from server.toml; add --migrate --pin SLUG… once for a v1 database
systemctl --user is-active agent-memory
python3 service/client.py --config ~/.config/agent-memory/server-health.json status
```

`install-user.py` installs only the server and its own health/maintenance credentials. It preserves session client executables, hooks, skills, default `client.json` and existing client tokens, even if they select another server. Its readiness probe uses the checkout CLI with `server-health.json`, not the installed session client. If the checkout has a legacy `sources/latest-catalog.json` and the state directory has none, it copies the discovery metadata across. It refuses linked worktrees.

`update-local.sh` runs these server-only steps after a merge. It never migrates a database or adopts a client release. Before pulling, it refuses installed client artifacts linked into the checkout. Preserve those exact installed bytes in a separate immutable directory and repoint their links before editing or pulling the checkout; do not treat this preservation as approval to install a newer client.

## User-approved updates on client machines

During normal recall, an outdated client receives an operational update notice with the exact release ID. Its agent explains that the release updates the client, recall hook and skill, then asks the local user **Update now or Later?** This applies equally to sessions on the server's computer. Only a matching installed release or an explicit deferral suppresses the notice. Silence, previous enrollment and a scheduled task are never approval. No background timer is created. In unattended sessions, report the offer and leave installation unchanged.

For an initial installation or migration from the old automatic updater, use an up-to-date checkout **only after the local user approves that release**:

```sh
python3 service/client_update.py check
python3 service/client_update.py enroll --approved-release RELEASE
agent-memory-update status
```

Replace RELEASE with the complete hash the user accepted. Subsequent updates use `agent-memory-update apply --approved-release RELEASE`. The flag binds the operation to that exact package; it is not independent proof of human consent. The agent must obtain the answer and obey host permissions. A changed server offer is rejected before candidate execution or installation and requires a new decision.

Choosing Later leaves software unchanged. Run `agent-memory-update later --release RELEASE` after that choice to suppress reminders for the same origin and release for 12 hours; a different release is a new offer. The deferral survives failed checks. Older clients without this command can respect Later within their current conversation until migrated. `check` and the compatibility command `run` only fetch small status metadata; neither downloads, executes or installs candidate code.

Each server build embeds one complete package: the Python client and updater, recall hook, dream-memory skill and catalog script, reflection prompt source, and README. A normal server rollout publishes it at authenticated `GET /v1/client-release`. Protocol **2** deliberately fails validation in the old protocol-1 unattended updater before staging. Existing old timers may continue to report that failure until the user approves migration; approved migration disables the old timer, and no path recreates it. The release ID binds the sorted paths and SHA-256 hashes of every file. Changing even a skill changes the release ID. TLS authenticates the source; hashes identify content and detect corruption, and are not independent signatures.

Enrollment uses the existing `~/.config/agent-memory/client.json` credential. Set up a dedicated recall/observe token with `machine.py add` and place its credential file there, whether the client is local or remote; never substitute the server-health credential, which cannot submit observations. Existing clients keep their credentials. Enrollment does not need root, SSH, a maintenance token or database access, and the presence of `server.toml` makes no difference. Python 3.11+ is required. A systemd user manager is needed only to stop an existing legacy timer during approved migration.

The updater pins the server origin at enrollment, allows HTTPS or literal loopback HTTP, rejects redirects and proxies, caps the response at 2 MiB, and accepts exactly the supported files. It stages a complete generation, checks hashes and Python syntax, and runs the candidate client's `status` and updater's `--help` before atomically switching `current`. Download, validation and smoke-check failures leave the active release unchanged and record an error for later retry. The previous generation is retained. This is not a guarantee against every runtime defect in future software; release tests remain necessary.

Managed links are `~/.local/bin/agent-memory-client`, `~/.local/bin/agent-memory-update`, `~/.claude/hooks/agent-memory-recall.py`, `~/.gemini/config/hooks/agent-memory-recall.py`, and `dream-memory` under both `~/.claude/skills` and `~/.agents/skills`. Existing files at those exact paths are preserved in `~/.local/share/agent-memory-client/bootstrap-backup` during enrollment. Credentials, project instruction files and other skills are untouched. Updates refuse locally changed managed links or release contents instead of overwriting them. The updater does not register missing agent hooks or create reflection tasks. Existing scheduler copies of the reflection prompt are not changed; its current source is available under the release's `ops` directory. Already loaded skills remain in a running agent's context until it reloads them or starts a new session.

### Windows clients

The client, updater and hook run on Windows with Python 3.11+ on `PATH` as `python`; the server is Linux only. `~` is the user profile folder (`%USERPROFILE%`). Windows users cannot create symlinks without Developer Mode or elevation, so enrollment there installs files instead:

- `current` and `previous` under `~/.local/share/agent-memory-client` are pointer files holding `releases/RELEASE`.
- `~/.local/bin/agent-memory-client.cmd` and `agent-memory-update.cmd` are launchers, and `~/.claude/hooks/agent-memory-recall.py` and `~/.gemini/config/hooks/agent-memory-recall.py` are stubs; all four run the file in the release `current` names, so updates do not rewrite them. Enrollment runs both launchers and fails if `python` on `PATH` cannot.
- Both `dream-memory` skill folders are copies of the current release's skill, replaced before `current` moves on each update; a failed copy puts the previous one back.

Updates refuse locally changed launchers or skill copies, as they do changed links. The server accepts only absolute POSIX project paths, so a Windows path is sent lowercased in that form: `/c/work/app` for `C:\Work\App`, and `/unc/host/share/app` for `\\host\share\app`. A project with an `origin` remote is matched by its remote on every machine as before. Add `%USERPROFILE%\.local\bin` to `PATH` to run `agent-memory-client` by name.

`agent-memory-update status` reports enrollment, installed release and last installation result. State and generations live under `~/.local/share/agent-memory-client`. If stopping a legacy timer fails, installation remains inactive; resolve the host restriction before retrying the approved release. Changing the trusted server origin requires an explicit enrollment migration, not an automatic redirect.

| Item | Location |
| --- | --- |
| Server executable | `~/.local/bin/agent-memory-server` |
| Separately approved client | `~/.local/bin/agent-memory-client` |
| Server config and token hashes | `~/.config/agent-memory/server.toml` |
| Server health and maintenance credentials | `~/.config/agent-memory/server-health.json`, `maintainer.json` (mode 0600) |
| Independently configured session credential | `~/.config/agent-memory/client.json` (mode 0600) |
| User unit | `~/.config/systemd/user/agent-memory.service` |
| Mirror | `<database dir>/mnt/shared-agent-memory/` |

Each token has explicit capabilities: `recall`, `observe`, `review` and `promote`. Session tokens in `client.json` normally have `recall` and `observe`; the hook and client use that selected server. The dedicated `memory-server-health` token has only `recall`. The maintenance token in `maintainer.json` has all four; dreams explicitly select it, including status and recall-log probes. Reads of the live store need `recall`. Version history and dream outputs need `review`; live writes need `promote`. To keep the service running after logout, run `loginctl enable-linger "$USER"`.

## Client

The client uses `client.json` by default, which allows `status`, `recall`, `ls`, `cat`, `observe` and `useful`. Every other command needs `--config ~/.config/agent-memory/maintainer.json`.

| Command | Does |
| --- | --- |
| `status` | Revision, memory count, pinned characters, pending observations, mirror state, recall-log path |
| `recall [--query Q] [--project DIR] [--role R] [--topic T]… [--client LABEL]` | Prints the start view, or with a query, only the matches. A `DIR` in a Git worktree maps to the main checkout |
| `ls [PREFIX] [--store S]`, `cat PATH\|memver_… [--store S]` | Lists memories; prints a memory or version as its exact bytes |
| `versions [PATH] [--created-by ACTOR] [--store S]` | Version history, newest first |
| `observe PATH FILE` | Records a candidate; a FILE of `-` reads stdin |
| `useful PATH --why TEXT` | Marks a recalled memory that helped |
| `write PATH FILE [--expected SHA] [--to NEW] [--store S]` | Creates; with `--expected`, updates or renames |
| `rm PATH [--expected SHA] [--store S]`, `redact ID` | Deletes a memory; erases an old version's content (`memver_…`) or an observation's body |
| `dream start [--sessions FILE]`, `dream show [ID] [--diff]`, `dream adopt ID REVIEW.json`, `dream cancel ID` | The dream cycle |
| `dream evaluate ID` | Preview the configured retrieval regression gate; needs review capability |

`--store` is `live` or a dream's output store id. Old `--limit`, `--budget` and `--json` flags on `recall` are accepted and ignored. Errors print `Error: …` and exit 1. The client never falls back to another store.

## HTTP API

Every `/v1` route needs `Authorization: Bearer TOKEN`. `/healthz` is unauthenticated and holds no data. `{store}` is `live` or a store id. Removed request keys are rejected.

| Route | Capability | Body → result |
| --- | --- | --- |
| `GET /v1/client-release` | recall | `{protocol: 2, release, files: {path: {sha256, content}}}`; immutable package embedded in the deployed server |
| `GET /v1/status` | recall | `{store_id, revision, memories, pinned_chars, observations_pending, dreams_running, mirror_dir, mirror_stale, recall_log, replay_enabled, client_release}` |
| `POST /v1/recall` | recall | `{project?, role?, topics?, query?, client?}` → `{revision, view, pinned, returned, text, client_update}`; `client_update` contains protocol, release, approval_required, available and deferred |
| `GET /v1/memory_stores/{store}/memories?path_prefix=` | read | `{data: [{id, path, title, content_sha256, memory_version_id, updated_at}]}` |
| `GET /v1/memory_stores/{store}/memories/{id}` | read | the same, plus `content` |
| `POST /v1/memory_stores/{store}/memories` | write | `{path, content}` → memory |
| `POST /v1/memory_stores/{store}/memories/{id}` | write | `{content?, path?, precondition?: {type: "content_sha256", content_sha256}}` → memory |
| `DELETE /v1/memory_stores/{store}/memories/{id}?expected_content_sha256=` | write | `{type: "memory_deleted", id}` |
| `GET /v1/memory_stores/{store}/memory_versions?memory_id=&created_by=` | review | `{data: [version]}`, newest first, without content |
| `GET /v1/memory_stores/{store}/memory_versions/{id}` | review | version with content |
| `POST /v1/memory_stores/{store}/memory_versions/{id}/redact` | promote | version |
| `POST /v1/observations` | observe | `{path, content}` → `{id}` |
| `POST /v1/feedback` | observe | `{path, why, project?}` → the log line; 404 unless `path` is a live memory, `why` 1–500 characters |
| `POST /v1/observations/{id}/redact` | promote | erases an observation's body everywhere it is stored |
| `POST /v1/dreams`, `GET /v1/dreams`, `GET /v1/dreams/{id}?diff=true` | review | `{sessions: [{source, locator, sha256?}]}` → dream; `{data: [dream]}`; dream (plus `diff` while running) |
| `POST /v1/dreams/{id}/adopt` | promote | `{summary, coverage, conflicts}` → dream |
| `GET /v1/dreams/{id}/evaluate` | review | Baseline versus exact prospective merged live state; no writes |
| `POST /v1/dreams/{id}/cancel` | review | dream |

"read" means `recall` for the live store and `review` for any other store; "write" means `promote` for the live store and `review` for any other store.

Clients report their generation using `X-Agent-Memory-Client-Release`. Legacy host-mode and protocol-1 enrollment headers do not suppress consent notices. Deferral headers `X-Agent-Memory-Deferred-Release` and `X-Agent-Memory-Defer-Until` name the current release and a UNIX expiry at most 12 hours ahead. These headers control the client's own notices, not capabilities or approval. A notice is appended only if the response still fits 9,500 characters and never displaces recalled evidence. An unknown installed release is offered an update regardless of physical location.

Errors:
- 400: invalid input.
- 401 / 403: authentication or capability.
- 404: an unknown object or route.
- 409 `{error, type, paths?}`: `precondition_failed`, `path_exists`, `slug_exists`, `store_archived`, `dream_running` (`paths` names the running dream), `pinned_budget_exceeded`, `adopt_conflict`.
- 413: a body over 4 MiB.

## Measured consolidation

An optional retrieval regression gate tests dreams before adoption. It uses the production renderer on the current live store and the exact prospective merge, inside the adoption transaction. A passing preview cannot approve a later changed candidate. Failed checks return 409 `replay_regression` with failing case IDs in `paths`; the live store, revision and pending observations remain unchanged, and the dream stays running for repair.

The status response exposes `replay_enabled` so deployment can be verified without starting a dream. Enable a prepared suite with `python3 service/install-user.py --replay-suite /absolute/path/to/replay-suite.json`; the normal installer preserves it on future updates. The operator configures a JSON suite through the optional top-level `replay_suite` absolute file path in `server.toml`. Keep the actual machine path in local configuration. The service validates it at startup and reloads it for each preview/adoption. A missing, malformed, empty or oversized configured suite fails closed. The installer and machine-token manager preserve this setting. No setting means existing adoption behavior, with no gate. Direct live writes by a promote-capable token are outside this dream gate.

Example suite (synthetic paths):

```json
{
  "version": 1,
  "cases": [
    {
      "id": "review-before-adoption",
      "request": {"project": "/work/example", "query": "review evidence"},
      "expected_full": ["/global/review-evidence.md"],
      "forbidden_visible": ["/projects/elsewhere/private-rule.md"],
      "max_chars": 9500
    },
    {
      "id": "unrelated-query",
      "request": {"query": "zebrafish"},
      "expect_empty": true,
      "max_chars": 9500
    }
  ]
}
```

Requests accept `project`, `remote`, `role`, `topics` and `query`; omitted values are empty. An empty query tests the start view. `expected_full` requires a body, not an index mention. `forbidden_full` checks bodies; `forbidden_visible` checks both bodies and actual index lines. It does not scan arbitrary text for embedded path strings. `expect_empty` explicitly requires neither body nor index matches and is only valid for task queries. An empty expected list alone does not mean abstention.

Each required-memory assertion is compared independently. An existing miss can remain, but losing another required memory rejects adoption even if a different miss was fixed. Forbidden exposure, `expect_empty` and `max_chars` are absolute guardrails: they must pass even when the baseline already fails. Neutral changes are allowed; a pass is not an improvement claim. Legitimate retirements/renames can require an operator-reviewed change to the suite; the dream API cannot supply replacement labels or an approval report.

The suite has 1–64 unique cases, at most 256 KiB, with at least one retrieval assertion and a 1–20,000 character limit per case. Combined baseline and candidate UTF-8 content/path bytes multiplied by case count must fit 32 MiB. This bounds extra replay work, not the service's existing database load. The work limit is checked before copying evaluator inputs. Large corpora require a smaller suite; do not silently disable a failed gate. Review-heavy replay holds the adoption write transaction; it is intentionally bounded and makes no model or network calls.

Preview/adoption captures the current UTC date once per comparison. Offline experiments require an explicit date. Characters are measured with a fixed revision of zero and mirror directory `/memory`, so changing revision digits or a machine path does not skew the comparison. These normalized characters are neither actual prompt tokens nor measured latency/cost.

Successful gated adoptions store `adoption.replay`: the canonical suite, evaluation date, source/dependency fingerprint, baseline revision, baseline/candidate path and exact-content hash manifests, per-case failures/repairs, and character counts. The source fingerprint covers `recall.rs`, `model.rs`, `replay.rs` and `Cargo.lock`; it is not a complete compiler/platform/build provenance record. Historical content remains in immutable live versions unless redacted. Keep the matching code revision for reproducibility. A preview persists nothing.

Offline experiments open no database:

```sh
service/target/release/agent-memory-server replay \
  --suite service/tests/fixtures/replay/suite.json \
  --baseline service/tests/fixtures/replay/baseline.json \
  --candidate service/tests/fixtures/replay/candidate.json \
  --as-of 2026-12-03
```

Snapshot files are JSON arrays of `{ "path": "…", "content": "complete memory Markdown" }`, up to 16 MiB each and 10,000 memories, validated with the real memory parser. Exit status is 0 for a passing comparison, 2 for failed checks (with a JSON report), and 1 for invalid input or execution failure. No live-memory export is performed automatically.

These are visible regression/development cases, not a hidden test set. The gate cannot tell whether the text at a returned path became false, whether an agent followed it, or whether task outcomes improved. Evidence review remains necessary. See [the research and development design](../docs/design/bio-inspired-memory.md) for the outcome-learning architecture and the limits of the biological analogy.

Each recall appends a line to `recall-log.jsonl` next to the database: `ts`, `client` (the request label, else the token name), `project`, `query`, `role`, `topics`, `revision`, `view`, `pinned`, `returned`, `chars`. Each `/v1/feedback` call appends `ts`, `client` (the token name), `project`, `path`, `why`, `revision` and `view: "useful"`; unlike a recall, it fails if the line can't be written. Neither changes memories or recall.

## Other machines (Tailscale)

Other machines of the same user can recall memories and suggest lessons. The service stays on loopback; `tailscale serve` publishes it to the tailnet over HTTPS (never `funnel`, which is public, and never `listen = "0.0.0.0:…"`).

```sh
tailscale serve --bg --https=8787 http://127.0.0.1:8787
python3 service/machine.py add laptop --url https://THIS-MACHINE.TAILNET.ts.net:8787
```

`machine.py add` makes a token with `recall` and `observe` only, adds it to `server.toml` (backing the old file up to `runtime/`), restarts the service and writes `~/.config/agent-memory/machine-laptop.json` (mode 0600; the secret is never printed). Copy that file to the other machine as `~/.config/agent-memory/client.json` and install the client there (`client.py` is standard library only). `machine.py ls` lists the machine tokens and `machine.py rm laptop` revokes one. Limit port 8787 to your own devices in the tailnet ACLs (an `acls` rule whose `src` is your devices, or tagged ones, and whose `dst` is this machine on port 8787); otherwise every device on the tailnet, shared-in ones included, can reach `/healthz` and try tokens. `rm` also deletes the credentials file here, but not the copy on the other machine.

The dream and the maintenance token stay on this machine, because the dream reads this machine's session logs and the recall log. A remote agent's observation must carry the user's own quoted words with provider, machine, session id and date, since the dream can't open a log on another machine. Remote session logs are not uploaded; only recalls, observations and `useful` marks come from other machines. To have a client's sessions count in the dream, a session on that machine does the daily reflection in the skill's "On another machine" section: it reads its own logs there and sends only distilled lessons, each with a quoted user message, through `observe`. `ops/client-daily-reflection.md` is the prompt for that daily run, which the client's own agent schedules. The other machine also needs the client, and the hook or skill if its agents should recall and observe by themselves.

## Backup and moving to the Pi

```sh
umask 077
~/.local/bin/agent-memory-server backup --database /absolute/path/memory.sqlite3 --output /absolute/path/new-backup.sqlite3
```

To move hosts:
1. Stop the old service, make a final backup and transfer it.
2. Build the same locked source natively on the 64-bit Pi.
3. Install it with `deploy/agent-memory.service` and a `server.toml` based on `deploy/server.example.toml`, which shows how to make each token.
4. Start only the new service, then point each client's `url` at it.

HTTP is unencrypted, so on an untrusted LAN use an SSH tunnel or an HTTPS proxy. ARM hardware is untested.
