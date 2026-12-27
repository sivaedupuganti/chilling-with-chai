"""The page's own scripts and styles, joined in the order index.html loads them."""

import re
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "public"
INDEX_HTML = (PUBLIC / "index.html").read_text(encoding="utf-8")
SCRIPTS = re.findall(r'<script src="/([\w.-]+\.js)', INDEX_HTML)
STYLESHEETS = re.findall(r'<link rel="stylesheet" href="/([\w.-]+\.css)', INDEX_HTML)
JS = "\n".join((PUBLIC / name).read_text(encoding="utf-8") for name in SCRIPTS)
CSS = "\n".join((PUBLIC / name).read_text(encoding="utf-8") for name in STYLESHEETS)
