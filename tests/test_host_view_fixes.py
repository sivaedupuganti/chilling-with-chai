"""Unit tests for Issue #49: Host lobby view dark-mode room code, SMS removal, and clear game switcher UX."""

import re
import unittest

from tests.frontend import CSS, INDEX_HTML, JS


class TestHostViewFixesIssue49(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = JS
        cls.css = CSS
        cls.html = INDEX_HTML

    def test_host_can_copy_the_link_or_send_it_on_whatsapp(self):
        share = self.js[self.js.index('<div class="host-lobby-share">'):]
        share = share[:share.index("</div>")]
        for button in ('id="btn-share-whatsapp"', 'id="btn-copy-link"', 'id="btn-share-link"'):
            self.assertIn(button, share)

    def test_qr_card_not_forced_white_in_dark_mode(self):
        """Dark mode keeps .qr-box white for scanning while .qr-card uses dark surface so room code is visible."""
        # Must NOT force .qr-card to background: #ffffff in dark mode
        white_qr_card = re.search(
            r'html\[data-theme="dark"\][^{]*\.qr-card[^{]*\{[^}]*background:\s*#fff(?:fff)?;',
            self.css,
            re.IGNORECASE,
        )
        self.assertIsNone(white_qr_card, ".qr-card must not be forced to white background in dark mode")

        # .qr-box stays white in dark mode for QR camera scannability
        self.assertIn('html[data-theme="dark"] .qr-box', self.css)
        # .qr-card explicitly uses dark theme surface & ink tokens
        dark_qr_card = re.search(
            r'html\[data-theme="dark"\]\s*\.qr-card\s*\{([^}]*)\}',
            self.css,
        )
        self.assertIsNotNone(dark_qr_card)
        body = dark_qr_card.group(1)
        self.assertIn("background: var(--surface)", body)
        self.assertIn("color: var(--ink)", body)

        # Room code has explicit high-contrast dark mode rule
        dark_code = re.search(
            r'html\[data-theme="dark"\]\s*\.qr-card\s*\.room-code-huge\s*\{([^}]*)\}',
            self.css,
        )
        self.assertIsNotNone(dark_code)
        self.assertIn("color: #f8fafc", dark_code.group(1))

    def test_sms_mobile_share_option_removed(self):
        """Issue #49: SMS share button and sms: handler are removed from lobby share block."""
        self.assertNotIn('id="btn-share-sms"', self.js)
        self.assertNotIn("sms:?&body=", self.js)
        self.assertNotIn('trackShareEvent("sms"', self.js)
        # Copy Join Link remains the primary invite action
        self.assertIn('id="btn-copy-link"', self.js)

    def test_host_game_switcher_stays_visible_outside_settings(self):
        host = self.js.split("function renderHostLobby(", 1)[1].split("function renderTeamLobby(", 1)[0]
        heading = host.index('class="host-lobby-heading"')
        switcher = host.index('class="btn-switch-game-pill" data-open-switch-game="true"')
        invite = host.index('class="host-lobby-invite panel-card"')
        settings = host.index('id="host-lobby-settings"')
        self.assertLess(heading, switcher)
        self.assertLess(switcher, invite)
        self.assertLess(invite, settings)
        self.assertEqual(host.count('data-open-switch-game="true"'), 1)
        self.assertIn("no QR re-scan needed", self.html)
        self.assertIn(".btn-switch-game-pill", self.css)
        self.assertIn('html[data-theme="dark"] .btn-switch-game-pill', self.css)

    def test_host_lobby_defaults_to_closed_settings_and_restores_them_on_updates(self):
        self.assertIn('<details id="host-lobby-settings" class="host-lobby-details panel-card">', self.js)
        self.assertIn('querySelectorAll("details[id][open]")', self.js)
        self.assertIn("details.open = true", self.js)

    def test_mobile_share_actions_avoid_orphan_grid_slot(self):
        """On mobile <= 640px, Copy Join Link spans full width for a balanced layout."""
        self.assertIn(".share-link-actions #btn-copy-link", self.css)
        self.assertIn("grid-column: 1 / -1", self.css)

    def test_asset_cache_bust_bumped(self):
        """index.html references bumped versions for styles.css and app.js."""
        self.assertIn('/styles.css?v=26', self.html)
        self.assertIn('/app.js?v=28', self.html)

    def test_room_updates_keep_typing_focus_and_scroll(self):
        """Issue #15: every screen keeps fields, caret and scroll, not a hand-picked few."""
        render = self.js[self.js.index("\nfunction render() {") : self.js.index("\nfunction captureViewState(")]
        self.assertIn("screen === lastScreen ? captureViewState(root)", render)
        self.assertLess(render.index("captureViewState(root)"), render.index("renderView(root)"))
        view = self.js[self.js.index("\nfunction renderView(root) {") : self.js.index("\nfunction bindGlobalEvents(")]
        self.assertNotIn(".focus()", view)
        self.assertIn("updateStarshotResultCards(listEl)", view)


if __name__ == "__main__":
    unittest.main()
