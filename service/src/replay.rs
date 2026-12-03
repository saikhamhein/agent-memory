//! Bounded retrieval experiments using the production renderer. No database or model calls.
//! Labels are a regression specification, not evidence that a memory is true.
use crate::{
    Result,
    model::{self, Memory, invalid},
    recall,
};
use chrono::NaiveDate;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{collections::BTreeSet, io::Read, path::Path};

pub const MAX_SUITE_BYTES: usize = 256 * 1024;
pub const MAX_SNAPSHOT_BYTES: usize = 16 * 1024 * 1024;
pub const MAX_CASES: usize = 64;
/// Combined baseline/candidate UTF-8 bytes scanned over all cases.
pub const MAX_REPLAY_WORK: usize = 32 * 1024 * 1024;

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Suite {
    pub version: u32,
    pub cases: Vec<Case>,
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Case {
    pub id: String,
    #[serde(default)]
    pub request: Request,
    #[serde(default)]
    pub expected_full: Vec<String>,
    #[serde(default)]
    pub forbidden_full: Vec<String>,
    #[serde(default)]
    pub forbidden_visible: Vec<String>,
    /// An empty expected list alone does NOT assert abstention.
    #[serde(default)]
    pub expect_empty: bool,
    /// Normalized rendered characters, not tokens. Includes headings/index lines.
    pub max_chars: usize,
}

#[derive(Clone, Default, Deserialize, Serialize)]
#[serde(default, deny_unknown_fields)]
pub struct Request {
    pub project: String,
    pub remote: String,
    pub role: String,
    pub topics: Vec<String>,
    pub query: String,
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Entry {
    pub path: String,
    pub content: String,
}

/// Limit while reading, including files that grow after opening.
pub fn read_bounded(path: &Path, limit: usize) -> Result<String> {
    let mut bytes = Vec::new();
    std::fs::File::open(path)?
        .take((limit + 1) as u64)
        .read_to_end(&mut bytes)?;
    if bytes.len() > limit {
        return Err(invalid("Replay input exceeds its byte limit"));
    }
    String::from_utf8(bytes).map_err(|_| invalid("Replay input must be UTF-8"))
}

impl Suite {
    pub fn load(path: &Path) -> Result<Self> {
        Self::parse(&read_bounded(path, MAX_SUITE_BYTES)?)
    }
    pub fn parse(text: &str) -> Result<Self> {
        if text.len() > MAX_SUITE_BYTES {
            return Err(invalid("Replay suite exceeds its byte limit"));
        }
        model::check_secrets(text)?;
        let suite: Self = serde_json::from_str(text)
            .map_err(|e| invalid(&format!("Invalid replay suite: {e}")))?;
        suite.validate()?;
        Ok(suite)
    }
    pub fn validate(&self) -> Result<()> {
        let encoded = serde_json::to_string(self)?;
        if encoded.len() > MAX_SUITE_BYTES {
            return Err(invalid("Replay suite exceeds its byte limit"));
        }
        model::check_secrets(&encoded)?;
        if self.version != 1 || self.cases.is_empty() || self.cases.len() > MAX_CASES {
            return Err(invalid("Replay suite needs version 1 and 1 to 64 cases"));
        }
        let mut ids = BTreeSet::new();
        for c in &self.cases {
            if c.id.trim().is_empty() || c.id.len() > 120 || !ids.insert(&c.id) {
                return Err(invalid(
                    "Replay case IDs must be nonempty, unique and at most 120 bytes",
                ));
            }
            if c.max_chars == 0 || c.max_chars > 20_000 {
                return Err(invalid(
                    "Every replay case needs max_chars between 1 and 20000",
                ));
            }
            if c.expected_full.is_empty()
                && c.forbidden_full.is_empty()
                && c.forbidden_visible.is_empty()
                && !c.expect_empty
            {
                return Err(invalid(
                    "Replay cases need a retrieval assertion, not only a cost limit",
                ));
            }
            if c.expect_empty && (!c.expected_full.is_empty() || c.request.query.trim().is_empty())
            {
                return Err(invalid(
                    "expect_empty needs a task query and no expected_full paths",
                ));
            }
            for paths in [&c.expected_full, &c.forbidden_full, &c.forbidden_visible] {
                let mut unique = BTreeSet::new();
                if paths.len() > 128 {
                    return Err(invalid("Too many replay labels"));
                }
                for path in paths {
                    // Reuse the real scope/path validator, independently of snapshot membership.
                    model::validate_path(path)?;
                    if !unique.insert(path) {
                        return Err(invalid("Duplicate replay label"));
                    }
                }
            }
            if c.expected_full
                .iter()
                .any(|p| c.forbidden_full.contains(p) || c.forbidden_visible.contains(p))
            {
                return Err(invalid(
                    "A replay path cannot be both expected and forbidden",
                ));
            }
            for path in [&c.request.project, &c.request.remote] {
                if !path.is_empty() {
                    model::absolute_path(path)?;
                }
            }
            if c.request.query.len() > 2000
                || c.request.role.len() > 120
                || c.request.topics.len() > 16
                || c.request.topics.iter().any(|t| t.len() > 120)
            {
                return Err(invalid("Replay request exceeds its bounds"));
            }
        }
        Ok(())
    }
}

fn snapshot(entries: &[Entry]) -> Result<(Vec<Memory>, String, Value)> {
    if entries.len() > 10_000 {
        return Err(invalid("Replay snapshot exceeds 10000 memories"));
    }
    let mut sorted: Vec<_> = entries.iter().collect();
    sorted.sort_by(|a, b| a.path.cmp(&b.path));
    let mut paths = BTreeSet::new();
    let mut slugs = BTreeSet::new();
    let mut pinned = 0;
    let mut memories = Vec::new();
    let mut manifest = Vec::new();
    for e in sorted {
        let m = model::parse(&e.path, &e.content)?;
        if !paths.insert(e.path.clone()) || !slugs.insert(m.scope.slug.clone()) {
            return Err(invalid("Replay snapshot has duplicate paths or slugs"));
        }
        if m.meta["pinned"] == true {
            pinned += model::block_len(&m);
        }
        manifest.push(json!({"path": e.path, "content_sha256": model::hash(e.content.as_bytes())}));
        memories.push(m);
    }
    if pinned > model::PINNED_BUDGET {
        return Err(invalid("Replay snapshot exceeds pinned budget"));
    }
    let manifest = json!(manifest);
    let digest = model::hash(serde_json::to_string(&manifest)?.as_bytes());
    Ok((memories, digest, manifest))
}

fn score(memories: &[Memory], case: &Case, as_of: NaiveDate) -> Value {
    let r = &case.request;
    let request = recall::Request {
        project: r.project.clone(),
        remote: r.remote.clone(),
        role: r.role.clone(),
        topics: r.topics.clone(),
        query: r.query.clone(),
    };
    // Stable presentation metadata prevents revision/path length from changing cost scores.
    let result = recall::recall_at(memories, 0, "/memory", &request, as_of);
    let mut failed = BTreeSet::new();
    for path in &case.expected_full {
        if !result.returned.contains(path) {
            failed.insert(format!("missing:{path}"));
        }
    }
    for path in &case.forbidden_full {
        if result.returned.contains(path) {
            failed.insert(format!("forbidden_full:{path}"));
        }
    }
    for path in &case.forbidden_visible {
        if result.returned.contains(path) || result.listed.contains(path) {
            failed.insert(format!("forbidden_visible:{path}"));
        }
    }
    if case.expect_empty && (!result.returned.is_empty() || !result.listed.is_empty()) {
        failed.insert("nonempty".into());
    }
    let chars = result.text.chars().count();
    if chars > case.max_chars {
        failed.insert("char_budget".into());
    }
    json!({"returned": result.returned, "listed": result.listed, "chars": chars, "failed": failed})
}

/// No newly failed individual assertion. Forbidden exposure, non-abstention and
/// explicit budgets are absolute guardrails, even if the baseline also fails.
pub fn compare(
    suite: &Suite,
    baseline: &[Entry],
    candidate: &[Entry],
    as_of: NaiveDate,
) -> Result<Value> {
    suite.validate()?;
    let bytes = baseline
        .iter()
        .chain(candidate)
        .try_fold(0usize, |n, e| {
            n.checked_add(e.path.len())?.checked_add(e.content.len())
        })
        .ok_or_else(|| invalid("Replay work limit exceeded"))?;
    if bytes.saturating_mul(suite.cases.len()) > MAX_REPLAY_WORK {
        return Err(invalid(
            "Replay work limit exceeded; reduce the suite or corpus",
        ));
    }
    let (before, baseline_hash, baseline_manifest) = snapshot(baseline)?;
    let (after, candidate_hash, candidate_manifest) = snapshot(candidate)?;
    let mut cases = Vec::new();
    let (mut regressions, mut fixes, mut hard_failures, mut before_chars, mut after_chars) =
        (0, 0, 0, 0, 0);
    for case in &suite.cases {
        let b = score(&before, case, as_of);
        let a = score(&after, case, as_of);
        let failures = |v: &Value| {
            v["failed"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_str().unwrap().to_owned())
                .collect::<BTreeSet<_>>()
        };
        let bf = failures(&b);
        let af = failures(&a);
        let newly_failed: Vec<_> = af.difference(&bf).cloned().collect();
        let repaired: Vec<_> = bf.difference(&af).cloned().collect();
        let hard: Vec<_> = af
            .iter()
            .filter(|s| !s.starts_with("missing:"))
            .cloned()
            .collect();
        regressions += newly_failed.len();
        fixes += repaired.len();
        hard_failures += hard.len();
        before_chars += b["chars"].as_u64().unwrap();
        after_chars += a["chars"].as_u64().unwrap();
        cases.push(json!({"id": case.id, "baseline": b, "candidate": a, "regressions": newly_failed, "repairs": repaired, "guardrail_failures": hard}));
    }
    let canonical_suite = serde_json::to_string(suite)?;
    let source = [
        include_str!("recall.rs"),
        include_str!("model.rs"),
        include_str!("replay.rs"),
        include_str!("../Cargo.lock"),
    ]
    .concat();
    Ok(json!({
        "kind": "retrieval_regression", "version": 1, "as_of": as_of.to_string(),
        "suite_sha256": model::hash(canonical_suite.as_bytes()),
        "evaluator_source_sha256": model::hash(source.as_bytes()),
        "baseline_sha256": baseline_hash, "candidate_sha256": candidate_hash,
        "baseline_manifest": baseline_manifest, "candidate_manifest": candidate_manifest,
        "suite": suite,
        "passed": regressions == 0 && hard_failures == 0,
        "summary": {"cases": cases.len(), "regressions": regressions, "repaired_assertions": fixes,
            "guardrail_failures": hard_failures, "baseline_chars": before_chars, "candidate_chars": after_chars},
        "cases": cases,
        "limits": "Visible regression cases; not held-out evaluation. Paths and normalized characters only; no proof of truth, task success, token savings or generalization."
    }))
}
