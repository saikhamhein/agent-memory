# Synthetic replay demonstration

These visible development fixtures demonstrate one retrieval-cue repair, retention of an existing cue, pinned startup coverage, project isolation, abstention and expiry. They contain no user data and provide no evidence of real-world improvement.

Run the `agent-memory-server replay` command in the service README with `--as-of 2026-12-03`. The candidate changes one title from “Validate proposed changes” to “Validate replay changes.” On six cases, the comparison repairs one missing-memory assertion with zero new regressions and zero guardrail failures. Normalized rendered characters increase from 1,033 to 1,129 because the repaired query now receives a body. This is a coverage improvement on a known example, not a cost saving or held-out result.

Swapping baseline and candidate rejects the lost cue with exit status 2. Separate Rust integration tests exercise distractor interference, concurrent live changes after preview, rejection without mutation, and successful repair/adoption.
