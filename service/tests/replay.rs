//! Independent behavioral labels, not goldens copied from the scoring algorithm.
mod common;
use agent_memory_server::{
    Error,
    replay::{self, Entry, Suite},
};
use common::{TempStore, content};
use serde_json::{Value, json};

const TARGET: &str = "/global/target.md";
fn entry(path: &str, title: &str) -> Entry {
    Entry {
        path: path.into(),
        content: content(title, "Keep the verified rule.", &json!({})),
    }
}
fn suite(cases: Value) -> Suite {
    Suite::parse(&json!({"version":1,"cases":cases}).to_string()).unwrap()
}
fn case(id: &str, query: &str, expected: &[&str]) -> Value {
    json!({"id":id,"request":{"query":query},"expected_full":expected,"max_chars":9500})
}
fn compare(suite: &Suite, baseline: &[Entry], candidate: &[Entry]) -> Value {
    replay::compare(suite, baseline, candidate, "2026-12-03".parse().unwrap()).unwrap()
}
fn base() -> Vec<Entry> {
    vec![
        entry(TARGET, "Alpha"),
        entry("/global/one.md", "Copper"),
        entry("/global/two.md", "Burmese"),
        entry("/global/three.md", "Diagrams"),
    ]
}
fn seed(ts: &mut TempStore, entries: &[Entry]) {
    for e in entries {
        ts.store
            .create("live", &e.path, &e.content, "token:test")
            .unwrap();
    }
}
fn review() -> Value {
    json!({"summary":"Fixture repair","coverage":"Synthetic replay only","conflicts":[]})
}

#[test]
fn a_repair_cannot_compensate_for_losing_a_different_requirement() {
    let s = suite(json!([case(
        "individual",
        "alpha",
        &[TARGET, "/global/other.md"]
    )]));
    let b = vec![entry(TARGET, "Alpha"), entry("/global/other.md", "Copper")];
    let a = vec![entry(TARGET, "Copper"), entry("/global/other.md", "Alpha")];
    let r = compare(&s, &b, &a);
    assert_eq!(r["passed"], false);
    assert_eq!(r["summary"]["regressions"], 1);
    assert_eq!(r["summary"]["repaired_assertions"], 1);
}

#[test]
fn failed_dream_leaves_state_unchanged_then_repaired_candidate_can_adopt() {
    let mut ts = TempStore::new();
    seed(&mut ts, &base());
    ts.store
        .observe(
            "/global/pending.md",
            &content("Pending", "Fixture", &json!({})),
            "token:session",
        )
        .unwrap();
    let dream = ts.store.dream_start(&json!([]), "token:test").unwrap();
    let id = dream["id"].as_str().unwrap();
    let out = dream["output_store_id"].as_str().unwrap();
    let s = suite(json!([case("preserve-alpha", "alpha", &[TARGET])]));
    let mut distractors = Vec::new();
    for n in 0..4 {
        distractors.push(
            ts.store
                .create(
                    out,
                    &format!("/global/distractor-{n}.md"),
                    &content("Alpha", "Repeated cue.", &json!({})),
                    "token:test",
                )
                .unwrap(),
        );
    }
    let before = ts.store.status().unwrap();
    let preview = ts.store.dream_evaluate(id, &s).unwrap();
    assert_eq!(preview["passed"], false);
    assert_eq!(ts.store.status().unwrap(), before, "preview is read-only");
    let error = ts
        .store
        .dream_adopt_checked(id, &review(), "token:test", Some(&s))
        .unwrap_err();
    assert!(matches!(
        error,
        Error::Conflict {
            kind: "replay_regression",
            ..
        }
    ));
    assert_eq!(ts.store.status().unwrap(), before);
    assert_eq!(ts.store.dream(id, false).unwrap()["status"], "running");
    for m in &distractors {
        ts.store
            .update(
                out,
                m["id"].as_str().unwrap(),
                Some(&content("Unrelated", "Unrelated note.", &json!({}))),
                None,
                None,
                "token:test",
            )
            .unwrap();
    }
    let fixed = ts.store.dream_evaluate(id, &s).unwrap();
    assert_eq!(fixed["passed"], true);
    let adopted = ts
        .store
        .dream_adopt_checked(id, &review(), "token:test", Some(&s))
        .unwrap();
    assert_eq!(adopted["status"], "completed");
    assert_eq!(adopted["adoption"]["replay"], fixed);
    assert_eq!(ts.store.status().unwrap()["observations_pending"], 0);
}

#[test]
fn adoption_retests_actual_merge_after_a_passing_preview() {
    let mut ts = TempStore::new();
    seed(&mut ts, &base());
    let d = ts.store.dream_start(&json!([]), "token:test").unwrap();
    let id = d["id"].as_str().unwrap();
    let out = d["output_store_id"].as_str().unwrap();
    ts.store
        .create(
            out,
            "/global/new-cue.md",
            &content("Alpha", "New cue.", &json!({})),
            "token:test",
        )
        .unwrap();
    let s = suite(json!([case("merged-interference", "alpha", &[TARGET])]));
    assert_eq!(ts.store.dream_evaluate(id, &s).unwrap()["passed"], true);
    // These valid unrelated live additions survive three-way merge, and change term frequency.
    seed(
        &mut ts,
        &[
            entry("/global/live-one.md", "Alpha"),
            entry("/global/live-two.md", "Alpha"),
        ],
    );
    let before = ts.store.status().unwrap();
    let preview = ts.store.dream_evaluate(id, &s).unwrap();
    assert_eq!(preview["cases"][0]["baseline"]["failed"], json!([]));
    assert_eq!(preview["passed"], false);
    assert!(
        ts.store
            .dream_adopt_checked(id, &review(), "token:test", Some(&s))
            .is_err()
    );
    assert_eq!(ts.store.status().unwrap(), before);
}

#[test]
fn index_exposure_is_not_full_recall_and_forbidden_index_counts() {
    let b = vec![entry(TARGET, "Alpha")];
    let mut a = b.clone();
    a[0].content = content("Alpha", &"x".repeat(6100), &json!({}));
    let s = suite(json!([case("body-lost", "alpha", &[TARGET])]));
    let r = compare(&s, &b, &a);
    assert_eq!(r["passed"], false);
    assert_eq!(r["cases"][0]["candidate"]["listed"], json!([TARGET]));
    let forbidden = suite(
        json!([{"id":"index-leak","request":{"query":"alpha"},"forbidden_visible":[TARGET],"max_chars":9500}]),
    );
    assert_eq!(
        compare(&forbidden, &[], &a)["summary"]["guardrail_failures"],
        1
    );
    let full_only = suite(
        json!([{"id":"body-only","request":{"query":"alpha"},"forbidden_full":[TARGET],"max_chars":9500}]),
    );
    assert_eq!(compare(&full_only, &[], &a)["passed"], true);
}

#[test]
fn fixed_date_scope_confidence_pins_and_empty_controls_use_real_renderer() {
    let e = vec![
        Entry {
            path: TARGET.into(),
            content: content("Alpha", "Temporary.", &json!({"expires":"2026-12-03"})),
        },
        Entry {
            path: "/global/pinned.md".into(),
            content: content("Pinned alpha", "Core rule.", &json!({"pinned":true})),
        },
        Entry {
            path: "/global/tentative.md".into(),
            content: content(
                "Alpha guess",
                "Not confirmed.",
                &json!({"confidence":"tentative"}),
            ),
        },
        entry("/projects/elsewhere/foreign.md", "Alpha"),
    ];
    let s = suite(json!([
        {"id":"expires-inclusive","request":{"query":"alpha","project":"/work"},"expected_full":[TARGET],"forbidden_visible":["/global/tentative.md","/projects/elsewhere/foreign.md","/global/pinned.md"],"max_chars":9500},
        {"id":"pinned-start","request":{"project":"/work"},"expected_full":["/global/pinned.md"],"forbidden_visible":["/global/tentative.md","/projects/elsewhere/foreign.md"],"max_chars":9500},
        {"id":"unrelated","request":{"query":"quantum"},"expect_empty":true,"max_chars":9500}
    ]));
    let r = compare(&s, &e, &e);
    assert_eq!(r["passed"], true);
    assert_eq!(r, compare(&s, &e, &e));
    let next = replay::compare(&s, &e, &e, "2026-12-04".parse().unwrap()).unwrap();
    assert_eq!(
        next["cases"][0]["candidate"]["failed"],
        json!([format!("missing:{TARGET}")])
    );
    assert_eq!(next["baseline_sha256"], r["baseline_sha256"]);
    assert_ne!(next["as_of"], r["as_of"]);
}

#[test]
fn neutral_is_allowed_but_not_claimed_as_a_gain_and_semantics_are_untested() {
    let s = suite(json!([case("alpha", "alpha", &[TARGET])]));
    let b = vec![entry(TARGET, "Alpha")];
    let mut a = b.clone();
    a[0].content = content("Alpha", "This body is deliberately wrong.", &json!({}));
    let r = compare(&s, &b, &a);
    assert_eq!(r["passed"], true, "path labels cannot judge truth");
    assert_eq!(r["summary"]["repaired_assertions"], 0);
    assert_ne!(r["baseline_sha256"], r["candidate_sha256"]);
    assert_eq!(
        compare(&s, &[], &[])["passed"],
        true,
        "an existing missing expected result is not a new regression"
    );
}

#[test]
fn hard_guardrails_fail_even_when_baseline_already_violates_them() {
    let b = vec![entry(TARGET, "Alpha")];
    for c in [
        json!({"id":"forbidden","request":{"query":"alpha"},"forbidden_full":[TARGET],"max_chars":9500}),
        json!({"id":"empty","request":{"query":"alpha"},"expect_empty":true,"max_chars":9500}),
        json!({"id":"cost","request":{"query":"alpha"},"expected_full":[TARGET],"max_chars":1}),
    ] {
        let r = compare(&suite(json!([c])), &b, &b);
        assert_eq!(r["passed"], false);
        assert_eq!(r["summary"]["regressions"], 0);
        assert_eq!(r["summary"]["guardrail_failures"], 1);
    }
}

#[test]
fn malformed_vacuous_and_oversized_suites_fail_closed() {
    let c = case("good", "alpha", &[TARGET]);
    for cases in [
        json!([]),
        json!([c.clone(), c.clone()]),
        json!([{"id":"empty","max_chars":9500}]),
        json!([{"id":"conflict","expected_full":[TARGET],"forbidden_visible":[TARGET],"max_chars":9500}]),
        json!([{"id":"invalid-path","expected_full":["../bad"],"max_chars":9500}]),
        json!([{"id":"empty-start","expect_empty":true,"max_chars":9500}]),
        json!([{"id":"duplicate","expected_full":[TARGET,TARGET],"max_chars":9500}]),
    ] {
        assert!(Suite::parse(&json!({"version":1,"cases":cases}).to_string()).is_err());
    }
    assert!(Suite::parse(&json!({"version":2,"cases":[c.clone()]}).to_string()).is_err());
    assert!(Suite::parse(&json!({"version":1,"cases":[c],"unknown":true}).to_string()).is_err());
    assert!(Suite::parse(&" ".repeat(replay::MAX_SUITE_BYTES + 1)).is_err());
    let s = suite(json!(
        (0..64)
            .map(|n| case(&format!("case-{n}"), "alpha", &[TARGET]))
            .collect::<Vec<_>>()
    ));
    let large: Vec<_> = (0..8)
        .map(|n| Entry {
            path: format!("/global/large-{n}.md"),
            content: content("Alpha", &"x".repeat(40000), &json!({})),
        })
        .collect();
    assert!(replay::compare(&s, &large, &large, "2026-12-03".parse().unwrap()).is_err());
    assert!(
        replay::compare(
            &suite(json!([case("valid", "alpha", &[TARGET])])),
            &base(),
            &[entry(TARGET, "Alpha"), entry(TARGET, "Beta")],
            "2026-12-03".parse().unwrap()
        )
        .is_err()
    );
}

#[test]
fn snapshot_hash_ignores_input_order_but_binds_exact_content_and_suite() {
    let b = base();
    let mut reverse = b.clone();
    reverse.reverse();
    let s = suite(json!([case("hash", "alpha", &[TARGET])]));
    let r = compare(&s, &b, &reverse);
    assert_eq!(r["baseline_sha256"], r["candidate_sha256"]);
    assert_eq!(r["suite"], serde_json::to_value(&s).unwrap());
    assert_eq!(r["evaluator_source_sha256"].as_str().unwrap().len(), 64);
}

#[test]
fn offline_cli_reports_failed_gate_with_exit_two_without_a_database() {
    let tmp = tempfile::tempdir().unwrap();
    let s = suite(json!([case("cli", "alpha", &[TARGET])]));
    for (name, value) in [
        ("suite", serde_json::to_value(s).unwrap()),
        ("baseline", serde_json::to_value(base()).unwrap()),
        ("candidate", json!([])),
    ] {
        std::fs::write(tmp.path().join(format!("{name}.json")), value.to_string()).unwrap();
    }
    let out = std::process::Command::new(env!("CARGO_BIN_EXE_agent-memory-server"))
        .arg("replay")
        .arg("--suite")
        .arg(tmp.path().join("suite.json"))
        .arg("--baseline")
        .arg(tmp.path().join("baseline.json"))
        .arg("--candidate")
        .arg(tmp.path().join("candidate.json"))
        .args(["--as-of", "2026-12-03"])
        .output()
        .unwrap();
    assert_eq!(
        out.status.code(),
        Some(2),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    let report: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(report["passed"], false);
    assert_eq!(std::fs::read_dir(tmp.path()).unwrap().count(), 3);
}
