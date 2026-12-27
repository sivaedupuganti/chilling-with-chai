"""Issue #20: the song clip on the Host screen starts by itself when it may, and says so clearly when it may not."""

import base64
import io
import re
import unittest
import wave

from tests.frontend import CSS, JS


def function_body(name):
    return re.search(rf"^function {name}\(.*?^}}", JS, re.M | re.S).group(0)


class TestHostAudio(unittest.TestCase):
    def test_host_taps_unlock_the_player_before_the_request_is_sent(self):
        for button, action in (("btn-start-game", "start_game"), ("btn-next-round", "next_round"), ("btn-skip-prompt", "skip_prompt")):
            handler = JS[JS.rindex(f'getElementById("{button}")?.addEventListener'):]
            handler = handler[: handler.index(f'sendAction({{ type: "{action}"')]
            self.assertLess(len(handler), 300, button)
            self.assertIn("primeHostAudio(state.room);", handler, button)

    def test_only_the_host_of_an_audio_game_is_unlocked(self):
        self.assertIn("!room?.isHost || !room.settings?.audioMode", function_body("primeHostAudio"))

    def test_the_unlocking_clip_is_valid_silence(self):
        head, tail, count = re.search(r'data:audio/wav;base64,([\w+/]+)\$\{"(\w+)"\.repeat\((\d+)\)\}', JS).groups()
        raw = base64.b64decode(head + tail * int(count))
        self.assertEqual(int.from_bytes(raw[4:8], "little"), len(raw) - 8)
        with wave.open(io.BytesIO(raw)) as clip:
            self.assertGreater(clip.getnframes(), 0)
            self.assertEqual(set(clip.readframes(clip.getnframes())), {0x80})

    def test_a_redraw_shows_what_the_player_is_doing(self):
        events = function_body("bindRoomEvents")
        self.assertIn("paintHostAudioCard();", events[: events.index('phase === "lobby"')])
        paint = function_body("paintHostAudioCard")
        self.assertIn("hostAudioEl.currentTime", paint)
        self.assertIn('classList.toggle("needs-tap", blocked)', paint)

    def test_only_a_refused_play_counts_as_blocked(self):
        play = function_body("playHostAudio")
        self.assertIn("if (run !== hostAudioRun) return;", play)
        self.assertIn('err?.name === "NotAllowedError" ? "blocked" : "failed"', play)

    def test_the_blocked_card_pulses_unless_motion_is_reduced(self):
        self.assertRegex(CSS, r"\.needs-tap #btn-host-audio-play \{[^}]*animation: hostAudioPulse")
        reduced = CSS[CSS.index("@media (prefers-reduced-motion: reduce) {\n  .host-audio-card"):]
        self.assertRegex(reduced, r"needs-tap #btn-host-audio-play \{\s*animation: none;")


if __name__ == "__main__":
    unittest.main()
