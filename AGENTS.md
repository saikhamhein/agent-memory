# Shared agent memory project

A local memory store shared by Codex, Claude Code, DeepSeek Harness and Antigravity. See README.md for how it works and service/README.md for the API, install and tests.

- Run the tests listed in service/README.md. They use temporary stores; never point a test at the live store.
- The service is the only writer. Sessions only suggest (`observe`); only a dream changes memories (`skill/dream-memory/SKILL.md`). Never edit the database or the mirror.
- This repository holds no machine paths. Each machine's facts live in `~/.config/agent-memory/server.toml` and its user-level agent instructions; `agent-memory-client status` reports the mirror and the recall log. Keep local config out of tracked files.
- Where a desktop scheduler runs the `daily-memory-dream` task, its prompt is a copy of `ops/daily-memory-dream.md`; after changing that file, copy it into the task. Don't create a schedule on a machine that has none.

## After every merged PR

In the main checkout on master, run `./update-local.sh`: without asking on the machine with the scheduled dream (the user's standing instruction, 2026-11-01), and only when authorized on any other. It fast-forwards to `origin/master`, builds the release binary and installs the server only. It must preserve installed clients, hooks, skills and default client credentials; a client on the same machine still requires its local user's approval for each release. Before pulling or editing a checkout, detach any legacy installed client artifacts linked into it while preserving their exact bytes. The update script refuses such links before pulling. Then check `systemctl --user is-active agent-memory`, `python3 service/client.py --config ~/.config/agent-memory/server-health.json status`, and the installed recall hook when present. Report server health separately from client release/adoption status.
