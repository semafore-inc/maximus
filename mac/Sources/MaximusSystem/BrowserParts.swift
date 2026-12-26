import Foundation

/// Tells a browser's own controls, such as the address bar, from what a web page shows.
enum BrowserParts {
    private static let browsers: Set<String> = [
        "com.apple.Safari", "com.apple.SafariTechnologyPreview", "com.google.Chrome", "com.google.Chrome.beta",
        "com.google.Chrome.dev", "com.google.Chrome.canary", "org.chromium.Chromium", "com.microsoft.edgemac",
        "com.brave.Browser", "company.thebrowser.Browser", "org.mozilla.firefox", "org.mozilla.firefoxdeveloperedition",
        "org.mozilla.nightly", "com.vivaldi.Vivaldi", "com.operasoftware.Opera",
    ]

    /// The choices of a list on a page open in a menu of the browser's. In a panel, as for a bookmark, Return presses the main
    /// button and opens no page.
    private static let panels: Set<String> = ["AXMenu", "AXPopover", "AXSheet", "AXDrawer"]

    static func isBrowser(_ bundle: String?) -> Bool { bundle.map(browsers.contains) ?? false }

    /// `roles` are the control's own role and those of everything above it, up to its window. Never a label, because a
    /// page can write any label.
    ///
    /// True needs a toolbar around the control, not only the lack of a web area: a browser that has not turned its page
    /// into Accessibility controls yet shows the page as a plain group. Tabs do not count, because Safari keeps the page
    /// inside them.
    static func isOwnPart(_ roles: [String]) -> Bool? {
        if roles.contains("AXWebArea") { return false }
        guard roles.last == "AXWindow", roles.contains("AXToolbar") else { return nil }
        return panels.isDisjoint(with: roles) ? true : nil
    }
}
