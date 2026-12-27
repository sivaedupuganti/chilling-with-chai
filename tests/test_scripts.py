"""The page's scripts share one global scope, so index.html has to load them all and no name can be used twice."""

import re
import unittest
from collections import Counter

from tests.frontend import JS, PUBLIC, SCRIPTS


class TestScripts(unittest.TestCase):
    def test_every_script_is_loaded_and_app_js_comes_last(self):
        self.assertEqual(sorted(SCRIPTS), sorted(p.name for p in PUBLIC.glob("*.js")))
        self.assertEqual(SCRIPTS[-1], "app.js")

    def test_no_two_scripts_declare_the_same_name(self):
        names = re.findall(r"^(?:async function|function|const|let|var|class) (\w+)", JS, re.M)
        self.assertGreater(len(names), 100)
        self.assertEqual([name for name, count in Counter(names).items() if count > 1], [])


if __name__ == "__main__":
    unittest.main()
