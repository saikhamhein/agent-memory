//! Client code is released with the server binary, never through mutable memories.
use crate::{Error, Result, model};
use serde_json::{Value, json};
use std::{collections::BTreeMap, sync::OnceLock};

pub const MAX_BYTES: usize = 2 * 1024 * 1024;
fn approval_notice(release: &str) -> String {
    format!(
        "\nClient software update available (release {release}). Ask the local user: Update now or Later? Update now installs the client, hook and dream-memory skill for this exact release. Later leaves software unchanged; the current updater can defer reminders for 12 hours. Do not install until the local user explicitly approves; silence or previous enrollment is not approval. After approval, use the user-approved update instructions in service/README.md from an up-to-date saikhamhein/agent-memory checkout; old updaters need migration.\n"
    )
}

/// Operational notice only: never displace recalled evidence to make room for it.
pub fn append_approval_notice(text: &mut String, release: &str) {
    let notice = approval_notice(release);
    if text.chars().count() + notice.chars().count() <= crate::recall::START_MAX {
        text.push_str(&notice);
    }
}

const FILES: &[(&str, &str)] = &[
    ("README.md", include_str!("../../README.md")),
    (
        "hooks/agent-memory-recall.py",
        include_str!("../../hooks/agent-memory-recall.py"),
    ),
    (
        "ops/client-daily-reflection.md",
        include_str!("../../ops/client-daily-reflection.md"),
    ),
    ("service/client.py", include_str!("../client.py")),
    (
        "service/client_update.py",
        include_str!("../client_update.py"),
    ),
    (
        "skill/dream-memory/SKILL.md",
        include_str!("../../skill/dream-memory/SKILL.md"),
    ),
    (
        "skill/dream-memory/scripts/catalog.py",
        include_str!("../../skill/dream-memory/scripts/catalog.py"),
    ),
];

fn build(files: &[(&str, &str)]) -> std::result::Result<Value, String> {
    let mut entries = BTreeMap::new();
    for (path, content) in files {
        entries.insert(
            *path,
            json!({"sha256": model::hash(content.as_bytes()), "content": content}),
        );
    }
    // Protocol 2 retains the canonical identity: sorted UTF-8 path, NUL, hex digest, newline.
    // The protocol bump makes old unattended updaters reject this package before staging.
    let canonical: String = entries
        .iter()
        .map(|(path, entry)| format!("{path}\0{}\n", entry["sha256"].as_str().unwrap()))
        .collect();
    let release =
        json!({"protocol": 2, "release": model::hash(canonical.as_bytes()), "files": entries});
    if serde_json::to_vec(&release)
        .map_err(|e| e.to_string())?
        .len()
        > MAX_BYTES
    {
        return Err("Embedded client release exceeds 2 MiB".into());
    }
    Ok(release)
}

/// Built once from compile-time bytes, so no request reads arbitrary filesystem paths.
pub fn bundle() -> Result<&'static Value> {
    static RELEASE: OnceLock<std::result::Result<Value, String>> = OnceLock::new();
    RELEASE
        .get_or_init(|| build(FILES))
        .as_ref()
        .map_err(|message| Error::Internal(anyhow::anyhow!(message.clone())))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn identity_binds_paths_and_bytes_independent_of_insertion_order() {
        let base = build(&[("b", "two"), ("a", "one")]).unwrap();
        assert_eq!(base, build(&[("a", "one"), ("b", "two")]).unwrap());
        assert_ne!(
            base["release"],
            build(&[("a", "one"), ("b", "changed")]).unwrap()["release"]
        );
        assert_ne!(
            base["release"],
            build(&[("a", "one"), ("c", "two")]).unwrap()["release"]
        );
    }

    #[test]
    fn oversize_embedded_release_fails_closed() {
        assert!(build(&[("too-big", &"x".repeat(MAX_BYTES))]).is_err());
    }

    #[test]
    fn notice_preserves_full_recall_and_counts_unicode_characters() {
        let release = "a".repeat(64);
        let notice = approval_notice(&release);
        let mut full = "x".repeat(crate::recall::START_MAX);
        append_approval_notice(&mut full, &release);
        assert_eq!(full, "x".repeat(crate::recall::START_MAX));
        let room = crate::recall::START_MAX - notice.chars().count();
        let mut exact = "မြ".repeat(room / 2) + if room % 2 == 1 { "x" } else { "" };
        append_approval_notice(&mut exact, &release);
        assert_eq!(exact.chars().count(), crate::recall::START_MAX);
        assert!(exact.ends_with(&notice));
        let mut too_long = "x".repeat(room + 1);
        append_approval_notice(&mut too_long, &release);
        assert_eq!(too_long, "x".repeat(room + 1));
    }
}
