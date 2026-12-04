---
name: daily-memory-dream
description: Autonomously consolidate new session lessons into the shared memory store, adopt the dream, then report what changed
---

Run the daily dream for the user's shared agent memory store, fully autonomously, from start to finish. The user is not present and does not want to be asked anything.

Follow the dream cycle in the `dream-memory` skill, `~/.agents/skills/dream-memory/SKILL.md`, every step, every run. It uses `agent-memory-client --config ~/.config/agent-memory/maintainer.json`. This prompt adds only what is specific to the schedule.

Use that explicit maintenance config for every server status and recall-log lookup too, including instructions from an older installed skill. A session's default `client.json` may select a different server even on this machine. This scheduled server-maintenance role does not authorize installing client or skill releases.

## Authorization
Dreams are autonomous by design. Scheduling this prompt is the user's standing authorization for every change inside the memory store. The author of this store gave it in these words:
- 2026-10-29: "updating the memory storage do not need my permission for the recurring dreaming task. I approve".
- 2026-11-01: "No need to propose me, work autonomously, You are fully authorise to update the memories in the memory store ... I want this whole process to be fully autonomously".

So this run may, without asking:
- start, edit, adopt and cancel dreams;
- add, edit, rewrite, merge, move, expire and delete memories, pinned ones included on the user's own words.

Never end the run with proposals, suggested changes or questions for the user. If something is uncertain, leave it out of the live store and note it in `coverage`. That is a decision, not a question.

The local catalog state maintained by the skill (immutable batches and explicit review acknowledgements) is also in scope. It contains only paths and hashes, not copied transcripts.

Out of scope, don't touch: git repositories, CLAUDE.md, AGENTS.md, skills, settings, hooks, services, other sessions, hardware, network, and anything outside the memory store. When a lesson is about an instruction file's wording, fix the matching memory instead and report it as done.

## Last run
The immutable catalog batch is the authoritative pending-review list. A scan or a dream end timestamp does not prove its logs were reviewed. Process offered versions even when older than a previous dream; deduplicate lessons already in memory. Retain overflow and partial reads, and acknowledge only fully processed content after successful adoption or a deliberate no-change cancellation. If a dream is already running, follow the skill's stale-dream rule; canceling stale work is not an acknowledgement.

When replay is configured, evaluate the candidate and repair supported retrieval regressions before adoption. Never weaken the operator-owned suite. Unresolved failures leave live memory unchanged and the session versions pending.

## Report
Short, past tense, for a phone; no questions, no "proposed" or "suggested" items:
- revision before → after, or "no change" when the dream was canceled;
- each memory added, changed or removed, one line each, with its evidence date;
- every pinned change on its own line;
- observations kept and dropped;
- day review across the sessions since the last dream: went wrong, went right, keep doing, stop doing, one line each with its behaviour; after each, `→ memory PATH`, or `→ report only` with the reason (only an item with no user words behind it);
- pinned characters out of 4,000;
- coverage gaps, pending/overflow/unavailable/unstable counts, and acknowledgement result;
- recall-use numbers, useful marks per memory, and any flag;
- unused memories and what was done with each.
