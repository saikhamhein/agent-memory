# From curated storage to measurable self-improvement

Review date: 2026-12-03. Status: first retrieval-control loop implemented locally; the broader outcome-learning architecture below is a development proposal. No production improvement or 100× gain has been established.

## Lead decision

Build a system that notices a repeated failure, identifies the failed memory operation, proposes a small repair, tests the repair against old and new situations, and retains it only when the evidence supports it. Its long-term advantage should come from needing fewer corrections and less maintenance for the same useful work.

The current system is a strong versioned store with an agent-driven editing process. It is not yet an empirically self-improving learner. The first delivered foundation is a trustworthy selection mechanism: a candidate must be able to lose an experiment. The implementation accompanying this review supplies an optional retrieval regression gate, not a general intelligence claim. Reliable capture is equally necessary; the rollout also adds durable pending versions and explicit review acknowledgements to address the catalog-loss finding below.

Three AI reviewers covered neuroscience, systems engineering and experimental evaluation. They were research agents, not human clinicians or scientific advisers. Their recommendations were treated as hypotheses. The systems reviewer favored an offline evaluator first; the evaluation reviewer favored an enforced gate. The lead chose both: one bounded evaluator, available offline and inside atomic dream adoption. This addresses the stale-approval problem without adding a second renderer, another database or model calls.

The reviewer caught two concrete integration defects during implementation: installer/token-management rewrites would have rejected or discarded the gate configuration, and a preliminary implementation copied large corpora before enforcing its work limit. Both were corrected. Consensus alone was not used as validation.

## What the biology supports

The engineering applications in this table are proposals inferred from the studies. They are not experimentally established effects in this software.

| Mechanism | Primary evidence and its limits | Engineering hypothesis and falsification |
| --- | --- | --- |
| Fast capture, slower integration | [McClelland, McNaughton & O’Reilly, 1995](https://stanford.edu/~jlmcc/papers/McCMcNaughtonOReilly95.pdf): complementary learning systems theory and simulations, not a database blueprint. | Retain observations separate from stable memories. Interleave old and new episodes during consolidation. Reject the extra machinery if it does not reduce interference at matched cost. |
| Targeted replay during sleep | [Rasch et al., 2007](https://pubmed.ncbi.nlm.nih.gov/17347444/): human odor-cue reactivation during slow-wave sleep improved a previously learned declarative task under specific conditions. | Replay original failure cues rather than rereading summaries indiscriminately. Reject if improvement vanishes on independently collected later cues. |
| Hippocampal ripple events contribute causally to memory, including while awake | [Girardeau et al., 2009](https://pubmed.ncbi.nlm.nih.gov/19749750/) disrupted hippocampal ripples and impaired rat spatial memory; [Jadhav et al., 2012](https://pubmed.ncbi.nlm.nih.gov/22555434/) found a role for awake ripples in a rat spatial task. This does not isolate replayed content as the causal ingredient or establish the same mechanism in software. | Test bounded consolidation at task boundaries as well as nightly review. Reject if reduced repair delay costs more than it saves or creates repeated unstable edits. |
| Retrieval practice beats familiarity in some delayed tests | [Roediger & Karpicke, 2006](https://pubmed.ncbi.nlm.nih.gov/16507066/): human experiments showed delayed-retention benefits from testing, with timing-dependent results. | Make candidates answer real challenge cues. Calling an unchanged deterministic renderer repeatedly cannot strengthen it; only a tested change can alter its behavior. |
| Selective review may be more useful than uniform review | [Schapiro et al., 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC6156217/): human awake-rest reactivation favored weakly learned items and predicted memory; correlational. [Mattar & Daw, 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC6203620/): a computational need/gain model, not a universal brain law. | Prioritize verified failures and likely future need while retaining random/rare-case coverage. Compare against uniform and recency-only review at identical budgets. |
| Spacing depends on the desired retention interval | [Cepeda et al., 2008](https://escholarship.org/uc/item/0kp5q19x): human learning experiments, not a universal calendar schedule. | Revalidate after corpus, policy or environment changes; compare with calendar review. Reject ritual replays that detect nothing and alter nothing. |
| Reactivation can support different updating outcomes | [Diekelmann et al., 2011](https://pubmed.ncbi.nlm.nih.gov/21258327/): human reactivation had different consequences in wakefulness and slow-wave sleep under an interference manipulation. | Diagnose retrieval, wording, scope, validity and execution failures separately. Reject an updater that handles every failure by raising priority or broadening a rule. |
| Renormalization is not permission to delete rare knowledge | [de Vivo et al., 2017](https://pubmed.ncbi.nlm.nih.gov/28154076/): mouse synaptic structural evidence relevant to scaling hypotheses. | Try reversible suppression, duplicate merging and faithful compression before forgetting. Reject compression that loses exceptions or rare important constraints. |

We should not copy biological rhythms, simulate neurons, or call a vector index a cortex merely to strengthen the metaphor. The useful abstraction is controlled plasticity: rapid experience, selective integration, competing hypotheses, and preservation of what still works.

## Audit findings

| Priority | Finding in the reviewed code | Action |
| --- | --- | --- |
| P1 | `Store::dream_adopt` originally checked schema, concurrency, uniqueness and pinned size, but not retrieval behavior. | Implemented optional paired replay inside adoption; retain evidence review. |
| P1 | `api::feedback` accepts positive `path/why/project` opinions without a recall ID, exact memory version, task outcome or deduplication key. | Next: outcome-linked episodes. Never use praise counts as truth or causal utility. |
| P1 | `catalog.py` advances scan hashes before reviewing the capped batch. Isolated reproduction: 101 changed logs → 100 selected → next scan selects zero without a review. | Implemented for rollout: durable pending versions, immutable offers, explicit hash acknowledgements, and persistent unavailable-version coverage. |
| P1 | Evidence content is structurally validated; authenticity and claim support are assessed by the dream procedure. | Keep normative authority unchanged. Develop provenance checks and a separate empirical-knowledge schema before learning from tests. |
| P2 | `recall::task` uses fixed lexical weights, discards short terms and removes terms present in more than half the candidates. Corpus growth can change matches. | Replay interference, short cues, paraphrases and negative controls before selecting a replacement policy. |
| P2 | Recall used the wall clock directly. | Added `recall_at`; production still uses current date, offline replay explicitly freezes it. |
| P2 | The dream skill requires whole-store review every run; usage records omit some reads and index exposures. | Establish durable review coverage and outcome telemetry before making consolidation incremental or deleting “unused” memory. |

The catalog reproduction used temporary synthetic logs. No live database or mirror was edited for this review. The existing Graphify graph was older than the current code, so findings were checked against source rather than accepted from the graph.

## Implemented first loop

```mermaid
flowchart LR
    O[Observations and user evidence] --> D[Existing dream agent proposes changes]
    D --> C[Isolated candidate store]
    C --> P[Plan exact merge with current live state]
    L[Current live store] --> P
    S[Operator-owned replay cases] --> E[Production recall on baseline and candidate]
    P --> E
    E -->|Fails a protected check| R[Report failures and repair candidate]
    R --> C
    E -->|Passes checks plus existing review| A[Atomic versioned adoption]
```

The optional suite cannot be supplied or replaced through the dream API. It is operator-controlled local configuration, not an isolation boundary against an agent with broader operating-system write access. A configured bad or missing suite rejects the operation. A disabled gate preserves the established API contract. Direct live writes remain outside the dream gate and require the existing promote capability.

The evaluator checks individual required full-body paths, forbidden body/index exposure, explicit empty-result controls, and normalized output-character limits. One repaired assertion cannot offset a different lost requirement. Existing missing results may remain, allowing truthful new corrections outside coverage; forbidden exposure, failed abstention and budgets must pass absolutely. A neutral pass does not mean improvement.

Adoption reruns the comparison on the exact prospective merged state in its write transaction. The captured date is current UTC; offline replay takes an explicit date. The stored report binds the suite, date, source/dependency fingerprint, current live revision, exact-content manifests and per-case results. Preview makes no writes. Resource bounds apply before extra corpus copies. See [service usage and schema](../../service/README.md#measured-consolidation).

The included six-case synthetic example repairs one previously missing cue without new regressions. Its normalized output grows from 1,033 to 1,129 characters. That is expected: a query that formerly received nothing now receives a rule. These fixtures are visible development examples, not held-out evidence or a 100× result.

A deliberately false body at an unchanged returned path can pass. Tests explicitly demonstrate this limitation. A complete learning system must judge actual behavior and evidence, not only path retrieval.

## Target architecture: three kinds of knowledge, one authority boundary

**Normative memory** records the user's instructions, preferences and explicit corrections. User authority is not an optimization target. A successful benchmark cannot authorize a new preference or weaken an instruction.

**Empirical memory** would record reproducible facts and procedures: environment preconditions, verified result, test/tool evidence, validity window, counterexamples and supersession links. This requires an explicit schema and evidence-policy change. It is proposed, not silently enabled by this patch. An agent's explanation of a success is weaker evidence than the observed result, and success alone does not prove the explanation.

**Experimental hypotheses** remain non-authoritative: candidate generalizations, predicted task benefits, uncertainty and disconfirming tests. They can allocate research work but cannot become instructions through repeated agent agreement.

An episode should link an original cue to the exact recalled versions, what was actually delivered, the chosen action and the observed outcome. Raw logs remain on their originating machine. Only bounded distilled records with provenance cross the existing service boundary. Useful/irrelevant/harmful/missed/unknown outcomes remain distinct; no feedback is not failure, and repeated marks from one episode are not independent evidence.

The diagnosis determines the repair: missing capture, wrong retrieval, lost exception, stale fact, wrong scope, contradictory update, or failure to act on a correctly recalled rule. A retrieval miss can justify a cue experiment. It cannot by itself justify changing the rule's meaning.

During consolidation, propose the smallest supported change and state what it should fix. Interleave recent failures, old successes, nearby negative examples and rare high-cost cases. Reserve an audit budget for memories that popularity-based scheduling would neglect. Compare failure-prioritized review with uniform and recency baselines before calling the scheduler intelligent.

Start policy search with existing decisions: cue wording, tags, redundant text, result allocation and lexical-ranking alternatives. Try a small declared candidate budget, stop on diminishing returns, and charge evaluation/consolidation costs to the candidate. Introduce embeddings or a learned selector only if their measured benefit exceeds their latency, maintenance and privacy costs.

Generalization should be an explicit experiment: propose a shared rule from multiple episodes, retain exceptions, then test another task family that did not create it. A procedural memory should eventually carry an executable check. Compression should preserve the ability to reconstruct supporting evidence. Forgetting should usually begin with reversible retrieval suppression, not destruction of provenance.

## Sequence and acceptance criteria

| Stage | Deliverable | Evidence required to advance |
| --- | --- | --- |
| 1 — Selection | Dated evaluator, exact-merge rejection, repair/retry, audit report. Implemented here, configuration opt-in. | Reject a harmful candidate without mutation; repair and adopt; invalidate passing preview after interfering live change. |
| 2 — Complete capture | Acknowledged catalog batches implemented for rollout; recall/episode/version IDs and bounded outcome records remain planned. | Overflow and interrupted review lose no episodes; late outcomes bind to the original versions; malformed records fail without influencing memory. |
| 3 — Better retrieval | Replay corpus of independently labeled real misses and successful tasks; candidate retrieval policies. | Improvements at fixed context budget across task families, with explicit negative controls and no protected-case regression. |
| 4 — Selective consolidation | Changed/failed-item queue plus rotating coverage; bounded candidate proposals. | Equal-quality outcomes at lower total review cost than full rereading; rare important memories remain covered. |
| 5 — Procedural learning | Separate empirical evidence schema, verified procedures, contradiction/expiry handling. | Independent task checks support the learned procedure; false/generalized/obsolete procedures are detected and reversible. |
| 6 — Adaptive development | Budgeted search over retrieval and consolidation policies with versioned releases. | Prospective downstream gains, uncertainty estimates, total-cost accounting and rollback on degradation. |

The remaining stage-2 priority is version-linked outcome records; the rollout addresses acknowledged catalog capture. Optimizing on incomplete episodes would create a more elaborate system that learns from a biased sample. Automatic repair generation, adaptive ranking, and event-triggered consolidation are not implemented in this patch.

## What “100×” must mean

Choose a denominator before experiments. Two possible targets are **100× fewer confirmed repeated-memory failures per comparable opportunity** or **100× less total memory-system cost per verified successful task at matched quality**. They are different claims. Retrieval accuracy is bounded; if it starts high, multiplying it by 100 is impossible.

Measure the baseline task mix, absolute errors, effective independent sample size, recall context, consolidation work, evaluation, retries, latency and compute costs. Do not multiply a reduction in token usage by a reduction in mistakes to invent a third improvement factor. A zero-error sample does not establish zero risk: under independent trials, the rough upper 95% bound is 3/n; related tasks reduce effective evidence. For a baseline error rate of 10%, even demonstrating a candidate rate below 0.1% with zero observed errors needs roughly 3,000 independent opportunities, before accounting for baseline uncertainty or repeated model selection.

Maintain development, regression and prospective evaluation data separately. Split by original episode/task family and time; paraphrases of one event stay together. Once a later case guides a repair, it is development data for subsequent claims. Repeatedly tuning against a nominal holdout undermines its independence; see [Dwork et al., adaptive data analysis](https://arxiv.org/abs/1411.2664).

For downstream offline comparisons, freeze model/settings and compare current memory, candidate memory, no memory, and equal-budget irrelevant memory. Use dry-run tasks rather than executing real external actions. Public suites such as [LongMemEval](https://arxiv.org/abs/2410.10813) and [LoCoMo](https://aclanthology.org/2024.acl-long.747/) suggest tests for temporal reasoning, updating and abstention, but do not replace this project's instruction-following and recurrence measures.

## Complexity to remove

Keep one service writer, SQLite, immutable versions, isolated dreams, compare-and-swap merging and capability separation. Keep one production renderer and one evaluator. Do not add an always-running researcher swarm, another vector database, neural simulation, or self-rating score as the next step.

After reliable coverage exists, replace mandatory whole-store rereading with change-driven review and bounded audits. Merge duplicate lessons while preserving evidence and exceptions. Retire stale facts based on validity evidence, not simply thirty quiet days. Reuse tests and procedural checks instead of repeatedly narrating the same lesson. The target is a smaller maintenance burden and fewer repeated mistakes, not a larger memory collection.
