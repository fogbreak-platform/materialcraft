//! Where the Help menu's links go: Fogbreak and this app's repository.

/// Help menu ids and the pages they open
pub(crate) const HELP_LINKS: &[(&str, &str)] = &[
    ("ui.help.tutorials", "https://fogbreak.io"),
    ("ui.help.releaseNotes", "https://github.com/fogbreak-platform/materialcraft/releases"),
    ("ui.help.requirements", "https://fogbreak.io"),
    ("ui.help.docs", "https://fogbreak.io"),
    ("ui.help.automation", "https://github.com/fogbreak-platform/materialcraft/blob/fogbreak-main/docs/control-protocol.md"),
    ("ui.help.troubleshooting", "https://fogbreak.io"),
    ("ui.help.discord", "https://fogbreak.io"),
    ("ui.help.bug", "https://github.com/fogbreak-platform/materialcraft/issues/new"),
    ("ui.help.feedback", "https://fogbreak.io"),
    ("ui.help.apps", "https://fogbreak.io"),
    ("ui.help.website", "https://fogbreak.io"),
    ("ui.help.news", "https://github.com/fogbreak-platform/materialcraft/releases"),
];

/// The page a Help menu id opens
pub(crate) fn url(id: &str) -> Option<&'static str> {
    HELP_LINKS.iter().find(|(link, _)| *link == id).map(|(_, url)| *url)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_link_is_an_https_page_of_fogbreak_or_this_repository() {
        for (id, url) in HELP_LINKS {
            let host = url.strip_prefix("https://").and_then(|rest| rest.split('/').next()).unwrap_or_default();
            assert!(["fogbreak.io", "github.com"].contains(&host), "{id}: {url}");
            assert!(!url.contains("github.com") || url.contains("/fogbreak-platform/materialcraft"), "{id}: {url}");
        }
        assert_eq!(url("ui.help.docs"), Some("https://fogbreak.io"));
        assert_eq!(url("ui.about"), None);
    }
}
