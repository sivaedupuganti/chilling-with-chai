"""Unit tests for Issue #26: 1-tap lobby invites & shareable post-game winner card."""

import re
import unittest

from tests.frontend import CSS, JS


class TestShareCardAndInvites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = JS
        cls.css = CSS

    def test_lobby_invite_copy_and_channels(self):
        """Lobby share block provides 1-tap WhatsApp, Copy Link, and Native Share (no SMS button per #49)."""
        self.assertIn("function buildInviteMessage(room)", self.js)
        self.assertIn("We're playing ${gameName} on Chilling with Chai!", self.js)
        self.assertIn("free, no app needed: ${joinUrl}", self.js)
        self.assertIn('https://wa.me/?text=${encodeURIComponent(inviteText)}', self.js)
        self.assertNotIn('id="btn-share-sms"', self.js)
        self.assertNotIn('sms:?&body=', self.js)
        self.assertIn('id="btn-share-whatsapp"', self.js)
        self.assertIn('id="btn-copy-link"', self.js)
        self.assertIn('id="btn-share-link"', self.js)

    def test_lobby_share_events_track_analytics(self):
        """Lobby invite buttons wire up defensive GTM/analytics share tracking."""
        self.assertIn("function trackShareEvent(channel, context, room)", self.js)
        self.assertIn('window.ChaiTrackEvent("share_click"', self.js)
        self.assertIn("window.dataLayer.push", self.js)
        self.assertIn('event: "cwc_share_click"', self.js)
        self.assertIn('trackShareEvent("whatsapp", "lobby", room)', self.js)
        self.assertNotIn('trackShareEvent("sms", "lobby", room)', self.js)

    def test_post_game_winner_card_canvas_and_recap(self):
        """Finished view renders a vanilla HTML5 Canvas winner card and Wordle-style copyable recap."""
        self.assertIn("function getWinnerCardSummary(room)", self.js)
        self.assertIn("function buildWinnerRecapText(room)", self.js)
        self.assertIn("function drawWinnerCardCanvas(canvas, room)", self.js)
        self.assertIn('canvas.getContext("2d")', self.js)
        self.assertIn("chillinwithchai.fun", self.js)
        self.assertIn('id="winner-card-canvas"', self.js)
        self.assertIn('id="winner-recap-preview"', self.js)
        self.assertIn('id="btn-share-result"', self.js)
        self.assertIn('id="btn-copy-recap"', self.js)
        self.assertIn('id="btn-download-card"', self.js)
        # Wordle-style podium bars + medals
        for token in ("🥇", "🥈", "🥉", "🟨", "🟧", "🟪"):
            self.assertIn(token, self.js)

    def test_post_game_share_result_web_share_and_fallback(self):
        """Share Result uses Web Share API with PNG file when supported, else downloads PNG + copies recap."""
        self.assertIn("function exportWinnerCardBlob(canvas)", self.js)
        self.assertIn("navigator.canShare({ files: [file] })", self.js)
        self.assertIn("await navigator.share({ title, text: recap, files: [file] })", self.js)
        self.assertIn("const saved = await downloadCardPng();", self.js)
        self.assertIn("const copied = await copyRecapText();", self.js)
        self.assertIn('trackShareEvent("winner_card_share", "post_game", finishedRoom)', self.js)
        self.assertIn('trackShareEvent("winner_recap_copy", "post_game", finishedRoom)', self.js)
        self.assertIn('trackShareEvent("winner_card_download", "post_game", finishedRoom)', self.js)

    def test_no_external_canvas_or_share_libraries(self):
        """Zero-dependency constraint: no html2canvas or external share scripts referenced."""
        self.assertNotRegex(self.js, re.compile(r"html2canvas|dom-to-image|cdn\.jsdelivr|unpkg\.com", re.I))

    def test_styles_cover_light_and_dark_themes(self):
        """Share buttons and winner card styles exist for both light mode and dark mode."""
        for selector in (
            ".btn-whatsapp",
            ".btn-sms",
            ".winner-share-card",
            ".winner-card-canvas",
            ".winner-recap-preview",
            ".winner-share-actions",
            'html[data-theme="dark"] .btn-whatsapp',
            'html[data-theme="dark"] .btn-sms',
            'html[data-theme="dark"] .winner-share-card',
            'html[data-theme="dark"] .winner-recap-preview',
        ):
            self.assertIn(selector, self.css)


if __name__ == "__main__":
    unittest.main()
