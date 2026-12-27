"""Google Search Console keeps checking for this file, so it must stay."""

import unittest
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "public"
NAME = "googleb5746cf53dc7d305.html"


class SiteVerificationTest(unittest.TestCase):
    def test_verification_file_is_in_place(self):
        content = (PUBLIC / NAME).read_text(encoding="utf-8").strip()
        self.assertEqual(content, f"google-site-verification: {NAME}")


if __name__ == "__main__":
    unittest.main()
