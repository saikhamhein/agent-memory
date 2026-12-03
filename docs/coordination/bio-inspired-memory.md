# Bio-inspired memory review handoff

Date: 2026-12-03. Branch: `codex/measured-memory-consolidation`.

## Delivered

- Three independent AI reviews: neuroscience literature, systems engineering, and evaluation/red team; lead integrated and challenged recommendations.
- Research, findings, target architecture and six-stage acceptance plan in `docs/design/bio-inspired-memory.md`.
- `service/src/replay.rs`: bounded evaluation through the actual production renderer, explicit dates, per-assertion results, negative controls, body/index distinction, manifests and fingerprints.
- Optional `replay_suite` local server configuration; read-only `dream evaluate`; exact prospective merge checked atomically at adoption; failed candidates remain repairable without live changes.
- Offline `agent-memory-server replay` command and synthetic example; no database access in offline mode.
- Installer and machine-token configuration round trips preserve the gate setting.
- Integration checks cover rejection/repair/adoption, a stale passing preview after concurrent changes, scope/confidence/expiry/pins, vacuous/broken suites, budgets, and the known semantic blind spot.

## Validation

- Full Rust suite: 113 passed.
- Strict Clippy (`--all-targets -- -D warnings`): passed.
- Locked release build: passed.
- Final full Python suite: 66 passed. The initial run exposed an existing README home-directory example that failed the repository path rule; changing it to a neutral example resolved the failure.
- Synthetic six-case CLI replay: one repaired assertion, zero new regressions/guardrail failures, normalized characters 1,033 → 1,129. Reversing candidate/baseline rejects one regression with exit status 2.
- Catalog-loss reproduction independently repeated by lead using temporary synthetic logs: 101 changed, 100 selected; second scan without review reports zero changed.
- Final systems review found no residual blocker after removing extra corpus copies before the work limit. Final scientific review corrected causal wording from replay content to ripple events. Final evaluation review confirmed the reported demonstration and limits.

## Approved rollout

The user explicitly approved implementation, merge and deployment on 2026-12-03. The rollout adds durable catalog pending versions, immutable offered batches, exact/partial/idempotent acknowledgements, persistent unavailable-version coverage, before/after hash verification in the review protocol, and automatic synchronization of an existing Claude scheduled dream prompt through the installer. It creates no schedule and changes no timing.

The rollout reviewer found an unavailable-log retention bug in the first catalog fix; it was corrected and independently re-reviewed with no remaining blockers. Targeted checks passed: 32 API tests, 9 catalog tests and 3 installer configuration/scheduler tests; documentation CLI checks also passed. The gate is prepared with eight independently authored checks against a private local snapshot of the actual 143-memory store. All expected retrievals and guardrails pass; the suite and snapshot are not repository artifacts.

Deployment sequence: merge the reviewed branch; run the tracked update script from master; install the local operator suite through `install-user.py --replay-suite`; verify active service, `replay_enabled`, unchanged live revision/counts, hook recall, binary equality and exact scheduler prompt synchronization. Actual deployment results belong in the final task report, not a speculative pre-deployment claim.

No 100× result, downstream task gain, autonomous repair generator or adaptive ranking has been established. The next development step is version-linked, deduplicated outcome episodes, then independently measured retrieval and consolidation improvements. Raw logs remain local; existing authority and evidence rules remain unchanged.

The pre-existing untracked `subsession-starts-findings.md` is unrelated to this change and must remain untouched.
