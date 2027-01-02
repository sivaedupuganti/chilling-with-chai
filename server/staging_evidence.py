"""Storage and HTML rendering for Staging evidence bundles.

Bundles live under `<ARCADE_DATA_DIR>/staging-evidence/<sha>/`:
  - `report.json`: structured summary (end-to-end results, DOM/40-player checks, issues, screen index)
  - `<filename>.png`: validated PNG screenshots (max 4 MB each, max 60 screens per SHA)

Writes are atomic (temp file + fsync + os.replace) and old releases beyond the newest 10 are pruned.
"""

from __future__ import annotations

import html
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

MAX_SCREEN_BYTES = 4 * 1024 * 1024  # 4 MB per PNG
MAX_REPORT_BYTES = 512 * 1024  # 512 KB for report.json
MAX_SCREENS_PER_SHA = 60
MAX_RELEASES = 10
MIN_EVIDENCE_KEY_LENGTH = 32

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_IHDR_PREFIX = b"\x00\x00\x00\x0dIHDR"

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,115}\.png$")
_SAFE_URL_RE = re.compile(r"^https?://[^\s\"'<>]+$", re.I)


class EvidenceError(ValueError):
    """Base validation error for staging evidence storage."""


class PayloadTooLargeError(EvidenceError):
    """Raised when an uploaded PNG or report exceeds its byte limit."""


class ScreenLimitError(EvidenceError):
    """Raised when a release already holds the maximum number of PNG screens."""


def default_evidence_root() -> Path:
    data_dir = Path(os.environ.get("ARCADE_DATA_DIR") or (Path(__file__).resolve().parent.parent / "data"))
    return data_dir / "staging-evidence"


def is_valid_sha(sha: str) -> bool:
    return isinstance(sha, str) and bool(_SHA_RE.fullmatch(sha))


def is_valid_screen_filename(filename: str) -> bool:
    if not isinstance(filename, str):
        return False
    if ".." in filename or "/" in filename or "\\" in filename:
        return False
    return bool(_FILENAME_RE.fullmatch(filename))


def is_valid_png(data: bytes) -> bool:
    if not isinstance(data, (bytes, bytearray)):
        return False
    if len(data) < 24 or len(data) > MAX_SCREEN_BYTES:
        return False
    return data[:8] == PNG_SIGNATURE and data[8:16] == PNG_IHDR_PREFIX


def _safe_http_url(url: Any) -> str:
    text = str(url or "").strip()
    if text and _SAFE_URL_RE.fullmatch(text):
        return text
    return ""


class StagingEvidenceStore:
    """Thread-safe atomic filesystem store for Staging evidence bundles."""

    def __init__(
        self,
        root: Optional[Path] = None,
        *,
        max_screens: int = MAX_SCREENS_PER_SHA,
        max_releases: int = MAX_RELEASES,
    ) -> None:
        self._root = Path(root) if root is not None else None
        self.max_screens = max(1, int(max_screens))
        self.max_releases = max(1, int(max_releases))
        self._lock = threading.RLock()
        self._last_touch_ns = 0
        self._recent_seq = 0
        self._recent_order: Dict[str, int] = {}

    @property
    def root(self) -> Path:
        return self._root if self._root is not None else default_evidence_root()

    def _release_dir(self, sha: str) -> Path:
        if not is_valid_sha(sha):
            raise EvidenceError("Invalid commit SHA (expected 40 lowercase hex characters).")
        base = self.root.resolve()
        candidate = (base / sha).resolve()
        if candidate.parent != base:
            raise EvidenceError("Invalid commit SHA path.")
        return candidate

    def _atomic_write(self, dest: Path, data: bytes) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.parent / f".tmp-{os.getpid()}-{threading.get_ident()}-{secrets.token_hex(6)}"
        try:
            with open(tmp, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, dest)
        except Exception:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise

    def _touch_release(self, sha_dir: Path) -> None:
        now_ns = max(time.time_ns(), self._last_touch_ns + 1)
        self._last_touch_ns = now_ns
        self._recent_seq += 1
        self._recent_order[sha_dir.name] = self._recent_seq
        try:
            os.utime(sha_dir, ns=(now_ns, now_ns))
        except OSError:
            pass

    def _release_sort_key(self, sha_dir: Path, keep_sha: str = "") -> Tuple[int, int, int, str]:
        try:
            mtime_ns = sha_dir.stat().st_mtime_ns
        except OSError:
            mtime_ns = 0
        return (
            1 if keep_sha and sha_dir.name == keep_sha else 0,
            mtime_ns,
            self._recent_order.get(sha_dir.name, 0),
            sha_dir.name,
        )

    def _prune_locked(self, keep_sha: str = "") -> List[str]:
        root = self.root
        if not root.is_dir():
            return []
        release_dirs = [p for p in root.iterdir() if p.is_dir() and is_valid_sha(p.name)]
        if len(release_dirs) <= self.max_releases:
            return []
        release_dirs.sort(key=lambda d: self._release_sort_key(d, keep_sha), reverse=True)
        pruned: List[str] = []
        for old_dir in release_dirs[self.max_releases :]:
            shutil.rmtree(old_dir, ignore_errors=True)
            self._recent_order.pop(old_dir.name, None)
            pruned.append(old_dir.name)
        return pruned

    def save_report(self, sha: str, report: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(report, dict):
            raise EvidenceError("Report payload must be a JSON object.")
        encoded = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        if len(encoded) > MAX_REPORT_BYTES:
            raise PayloadTooLargeError(f"Report exceeds {MAX_REPORT_BYTES} bytes.")
        with self._lock:
            sha_dir = self._release_dir(sha)
            self._atomic_write(sha_dir / "report.json", encoded)
            self._touch_release(sha_dir)
            pruned = self._prune_locked(keep_sha=sha)
        return {
            "ok": True,
            "sha": sha,
            "bytes": len(encoded),
            "evidenceUrl": f"/admin/evidence/{sha}",
            "pruned": pruned,
        }

    def save_screen(self, sha: str, filename: str, data: bytes) -> Dict[str, Any]:
        if not is_valid_screen_filename(filename):
            raise EvidenceError("Invalid screen filename (expected safe basename ending in .png).")
        if not isinstance(data, (bytes, bytearray)) or len(data) == 0:
            raise EvidenceError("Empty PNG payload.")
        if len(data) > MAX_SCREEN_BYTES:
            raise PayloadTooLargeError(f"PNG exceeds maximum size of {MAX_SCREEN_BYTES} bytes.")
        if not is_valid_png(data):
            raise EvidenceError("Invalid PNG image data.")
        with self._lock:
            sha_dir = self._release_dir(sha)
            dest = (sha_dir / filename).resolve()
            if dest.parent != sha_dir:
                raise EvidenceError("Invalid screen filename path.")
            existing_pngs = (
                [p for p in sha_dir.iterdir() if p.is_file() and is_valid_screen_filename(p.name)]
                if sha_dir.is_dir()
                else []
            )
            if not dest.exists() and len(existing_pngs) >= self.max_screens:
                raise ScreenLimitError(f"Maximum of {self.max_screens} screens per release reached.")
            self._atomic_write(dest, bytes(data))
            self._touch_release(sha_dir)
            pruned = self._prune_locked(keep_sha=sha)
        return {
            "ok": True,
            "sha": sha,
            "filename": filename,
            "bytes": len(data),
            "url": f"/admin/evidence/{sha}/{filename}",
            "pruned": pruned,
        }

    def has_evidence(self, sha: str) -> bool:
        if not is_valid_sha(sha):
            return False
        try:
            sha_dir = self._release_dir(sha)
        except EvidenceError:
            return False
        return (sha_dir / "report.json").is_file()

    def get_report(self, sha: str) -> Optional[Dict[str, Any]]:
        if not is_valid_sha(sha):
            return None
        try:
            report_path = self._release_dir(sha) / "report.json"
        except EvidenceError:
            return None
        if not report_path.is_file():
            return None
        try:
            parsed = json.loads(report_path.read_text(encoding="utf-8"))
            return parsed if isinstance(parsed, dict) else None
        except (OSError, ValueError):
            return None

    def list_screens(self, sha: str) -> List[str]:
        if not is_valid_sha(sha):
            return []
        try:
            sha_dir = self._release_dir(sha)
        except EvidenceError:
            return []
        if not sha_dir.is_dir():
            return []
        return sorted(p.name for p in sha_dir.iterdir() if p.is_file() and is_valid_screen_filename(p.name))

    def get_screen(self, sha: str, filename: str) -> Optional[bytes]:
        if not is_valid_sha(sha) or not is_valid_screen_filename(filename):
            return None
        try:
            sha_dir = self._release_dir(sha)
        except EvidenceError:
            return None
        dest = (sha_dir / filename).resolve()
        if dest.parent != sha_dir or not dest.is_file():
            return None
        try:
            return dest.read_bytes()
        except OSError:
            return None

    def list_releases(self) -> List[str]:
        root = self.root
        if not root.is_dir():
            return []
        dirs = [p for p in root.iterdir() if p.is_dir() and is_valid_sha(p.name)]
        dirs.sort(key=lambda d: self._release_sort_key(d), reverse=True)
        return [d.name for d in dirs]


staging_evidence = StagingEvidenceStore()


def _badge_class(result: Any) -> str:
    val = str(result or "").strip().lower()
    if val in ("pass", "passed", "ok", "success"):
        return "is-pass"
    if val in ("fail", "failed", "error"):
        return "is-fail"
    return "is-neutral"


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _render_screen_figure(sha: str, filename: str, label: str, available: set) -> str:
    if not filename or not is_valid_screen_filename(filename) or filename not in available:
        placeholder = "No screen captured" if not filename else f"Missing: {filename}"
        return (
            f'<figure class="ev-shot ev-shot-empty">'
            f'<figcaption>{_esc(label)}</figcaption>'
            f'<div class="ev-placeholder">{_esc(placeholder)}</div>'
            f"</figure>"
        )
    src = f"/admin/evidence/{sha}/{filename}"
    return (
        f'<figure class="ev-shot">'
        f'<figcaption>{_esc(label)} <span class="ev-file">{_esc(filename)}</span></figcaption>'
        f'<a href="{_esc(src)}" target="_blank" rel="noopener">'
        f'<img src="{_esc(src)}" alt="{_esc(label)}" loading="lazy" />'
        f"</a>"
        f"</figure>"
    )


def render_evidence_html(sha: str, report: Dict[str, Any], screens: Sequence[str]) -> str:
    """Render a self-contained light/dark HTML viewer for a Staging evidence bundle."""
    short_sha = sha[:7]
    available = set(screens)
    used_screens: set = set()

    status = str(report.get("status") or report.get("result") or "unknown").strip()
    before_sha = str(report.get("beforeSha") or report.get("liveSha") or "").strip()
    generated_at = str(report.get("generatedAt") or report.get("finishedAt") or "").strip()
    staging_url = _safe_http_url(report.get("stagingUrl"))
    stage_run_url = _safe_http_url(report.get("stageRunUrl") or (report.get("e2e") or {}).get("stageRunUrl"))

    e2e = report.get("e2e") if isinstance(report.get("e2e"), dict) else {}
    e2e_status = str(e2e.get("status") or status or "unknown").strip()
    e2e_summary = str(e2e.get("summary") or "").strip()
    e2e_passed = e2e.get("passed")
    e2e_failed = e2e.get("failed")
    e2e_flaky = e2e.get("flaky")
    e2e_notes = e2e.get("notes") if isinstance(e2e.get("notes"), list) else []

    checks = report.get("checks") if isinstance(report.get("checks"), dict) else {}
    dom_check = checks.get("dom") if isinstance(checks.get("dom"), dict) else {}
    room40_check = checks.get("fullRoom40") if isinstance(checks.get("fullRoom40"), dict) else {}
    problems = report.get("problems") if isinstance(report.get("problems"), list) else []

    # Build end-to-end summary metrics
    metric_chips: List[str] = []
    if e2e_passed is not None:
        metric_chips.append(f'<span class="ev-chip is-pass">Passed: {_esc(e2e_passed)}</span>')
    if e2e_failed is not None:
        cls = "is-fail" if int(e2e_failed or 0) > 0 else "is-pass"
        metric_chips.append(f'<span class="ev-chip {cls}">Failed: {_esc(e2e_failed)}</span>')
    if e2e_flaky is not None and int(e2e_flaky or 0) > 0:
        metric_chips.append(f'<span class="ev-chip is-neutral">Flaky: {_esc(e2e_flaky)}</span>')
    if dom_check:
        dom_ok = bool(dom_check.get("ok", True))
        dom_label = f"DOM checks: {'pass' if dom_ok else 'fail'}"
        if dom_check.get("viewsChecked") is not None:
            dom_label += f" ({dom_check.get('viewsChecked')} views)"
        metric_chips.append(f'<span class="ev-chip {"is-pass" if dom_ok else "is-fail"}">{_esc(dom_label)}</span>')
    if room40_check:
        r40_ok = bool(room40_check.get("ok", True))
        r40_players = room40_check.get("players", 40)
        metric_chips.append(
            f'<span class="ev-chip {"is-pass" if r40_ok else "is-fail"}">'
            f"40-player check ({_esc(r40_players)}p): {'pass' if r40_ok else 'fail'}</span>"
        )
    metric_chips.append(f'<span class="ev-chip is-neutral">Screens: {len(screens)}</span>')

    # Issues & before/after comparisons
    issues_raw = report.get("issues") if isinstance(report.get("issues"), list) else []
    issue_sections: List[str] = []
    for item in issues_raw:
        if not isinstance(item, dict):
            continue
        num = item.get("number") or item.get("issue") or ""
        pr_num = item.get("pr") or ""
        title = str(item.get("title") or (f"Issue #{num}" if num else "Release change")).strip()
        verdict = str(item.get("result") or "not tested").strip()
        summary = str(item.get("summary") or "").strip()
        issue_url = _safe_http_url(item.get("url"))
        pr_url = _safe_http_url(item.get("prUrl"))

        heading_bits = []
        if num:
            if issue_url:
                heading_bits.append(f'<a href="{_esc(issue_url)}" target="_blank" rel="noopener">#{_esc(num)}</a>')
            else:
                heading_bits.append(f"#{_esc(num)}")
        heading_bits.append(_esc(title))
        if pr_num:
            if pr_url:
                heading_bits.append(
                    f'<a class="ev-sub-link" href="{_esc(pr_url)}" target="_blank" rel="noopener">(PR #{_esc(pr_num)} ↗)</a>'
                )
            else:
                heading_bits.append(f'<span class="ev-sub-link">(PR #{_esc(pr_num)})</span>')

        check_items = item.get("items") if isinstance(item.get("items"), list) else []
        items_html = ""
        if check_items:
            li_parts = []
            for entry in check_items:
                if isinstance(entry, dict):
                    st = str(entry.get("result") or "").strip()
                    txt = str(entry.get("text") or "").strip()
                    li_parts.append(
                        f'<li><span class="ev-badge {_badge_class(st)}">{_esc(st or "note")}</span> {_esc(txt)}</li>'
                    )
                else:
                    li_parts.append(f"<li>{_esc(entry)}</li>")
            items_html = f'<ul class="ev-checklist">{"".join(li_parts)}</ul>'

        pairs_raw = item.get("screens") if isinstance(item.get("screens"), list) else []
        pairs_html_parts: List[str] = []
        for pair in pairs_raw:
            if not isinstance(pair, dict):
                continue
            pair_label = str(pair.get("label") or "Screen comparison").strip()
            before_file = str(pair.get("before") or "").strip()
            after_file = str(pair.get("after") or "").strip()
            if before_file:
                used_screens.add(before_file)
            if after_file:
                used_screens.add(after_file)
            before_note = str(pair.get("beforeNote") or "").strip()
            if before_file:
                before_fig = _render_screen_figure(sha, before_file, f"Before — {pair_label}", available)
            else:
                before_fig = (
                    f'<figure class="ev-shot ev-shot-empty">'
                    f'<figcaption>Before — {_esc(pair_label)}</figcaption>'
                    f'<div class="ev-placeholder">{_esc(before_note or "Not present on live site")}</div>'
                    f"</figure>"
                )
            after_fig = _render_screen_figure(sha, after_file, f"After — {pair_label}", available)
            pairs_html_parts.append(f'<div class="ev-pair">{before_fig}{after_fig}</div>')

        issue_sections.append(
            f'<article class="ev-card">'
            f'<header class="ev-card-head">'
            f'<h3>{" ".join(heading_bits)}</h3>'
            f'<span class="ev-badge {_badge_class(verdict)}">{_esc(verdict)}</span>'
            f"</header>"
            + (f'<p class="ev-summary">{_esc(summary)}</p>' if summary else "")
            + items_html
            + "".join(pairs_html_parts)
            + "</article>"
        )

    # Top-level before/after screen pairs (e.g. front page or 40-player room checks)
    top_pairs_raw = report.get("comparisons") if isinstance(report.get("comparisons"), list) else []
    comparison_html_parts: List[str] = []
    for pair in top_pairs_raw:
        if not isinstance(pair, dict):
            continue
        pair_label = str(pair.get("label") or "Screen comparison").strip()
        before_file = str(pair.get("before") or "").strip()
        after_file = str(pair.get("after") or "").strip()
        if before_file:
            used_screens.add(before_file)
        if after_file:
            used_screens.add(after_file)
        before_fig = _render_screen_figure(sha, before_file, f"Before — {pair_label}", available)
        after_fig = _render_screen_figure(sha, after_file, f"After — {pair_label}", available)
        comparison_html_parts.append(f'<div class="ev-pair">{before_fig}{after_fig}</div>')

    # Any remaining uploaded screens not referenced above
    remaining = [name for name in screens if name not in used_screens]
    meta_by_file: Dict[str, Dict[str, Any]] = {}
    if isinstance(report.get("screens"), list):
        for s in report["screens"]:
            if isinstance(s, dict) and s.get("filename"):
                meta_by_file[str(s["filename"])] = s
    gallery_html = ""
    if remaining:
        cards = []
        for fname in remaining:
            meta = meta_by_file.get(fname, {})
            lbl = str(meta.get("label") or fname.removesuffix(".png").replace("-", " ")).strip()
            cards.append(_render_screen_figure(sha, fname, lbl, available))
        gallery_html = (
            '<section class="ev-section">'
            '<h2>Additional Captured Screens</h2>'
            f'<div class="ev-grid">{"".join(cards)}</div>'
            "</section>"
        )

    problems_html = ""
    if problems:
        problems_html = (
            '<div class="ev-alert">'
            "<strong>Problems detected</strong>"
            f'<ul>{"".join(f"<li>{_esc(p)}</li>" for p in problems)}</ul>'
            "</div>"
        )

    notes_html = ""
    if e2e_notes:
        notes_html = f'<ul class="ev-notes">{"".join(f"<li>{_esc(n)}</li>" for n in e2e_notes)}</ul>'

    meta_items = [f"<span>Commit <code>{_esc(short_sha)}</code></span>"]
    if before_sha:
        meta_items.append(f"<span>Before (live) <code>{_esc(before_sha[:7])}</code></span>")
    if generated_at:
        meta_items.append(f"<span>Captured {_esc(generated_at)}</span>")
    if staging_url:
        meta_items.append(f'<a href="{_esc(staging_url)}" target="_blank" rel="noopener">Open Staging ↗</a>')
    if stage_run_url:
        meta_items.append(f'<a href="{_esc(stage_run_url)}" target="_blank" rel="noopener">Deploy Staging run ↗</a>')

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="robots" content="noindex, nofollow" />
  <title>Staging Evidence · {_esc(short_sha)} — Chilling with Chai</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #faf6f0;
      --surface: #ffffff;
      --surface-alt: #f3ece2;
      --ink: #1f1a17;
      --muted: #5a5047;
      --border: #d8cfc4;
      --accent: #0f766e;
      --accent-ink: #ffffff;
      --pass-bg: #dcfce7;
      --pass-ink: #14532d;
      --fail-bg: #fee2e2;
      --fail-ink: #7f1d1d;
      --neutral-bg: #ede7de;
      --neutral-ink: #3c342d;
      --link: #0f625c;
    }}
    html[data-theme="dark"] {{
      --bg: #11151c;
      --surface: #1a212c;
      --surface-alt: #232c3a;
      --ink: #f3efe9;
      --muted: #b6c0cf;
      --border: #334155;
      --accent: #2dd4bf;
      --accent-ink: #0b141a;
      --pass-bg: #14532d;
      --pass-ink: #dcfce7;
      --fail-bg: #7f1d1d;
      --fail-ink: #fee2e2;
      --neutral-bg: #293445;
      --neutral-ink: #e2e8f0;
      --link: #5eead4;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--ink);
      line-height: 1.5;
    }}
    a {{ color: var(--link); }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.92em;
      background: var(--surface-alt);
      padding: 0.1rem 0.35rem;
      border-radius: 4px;
    }}
    .ev-wrap {{
      max-width: 1240px;
      margin: 0 auto;
      padding: 1.25rem 1rem 3rem;
    }}
    .ev-topbar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.75rem;
      padding-bottom: 1rem;
      border-bottom: 1px solid var(--border);
      margin-bottom: 1.25rem;
    }}
    .ev-topbar h1 {{
      margin: 0;
      font-size: 1.45rem;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.5rem;
    }}
    .ev-actions {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.5rem;
    }}
    .ev-btn {{
      display: inline-flex;
      align-items: center;
      gap: 0.35rem;
      padding: 0.45rem 0.85rem;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--ink);
      text-decoration: none;
      font-size: 0.9rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .ev-btn:hover {{ background: var(--surface-alt); }}
    .ev-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 1.25rem;
      font-size: 0.92rem;
      color: var(--muted);
      margin-bottom: 1rem;
    }}
    .ev-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1rem 1.15rem;
      margin-bottom: 1rem;
    }}
    .ev-card-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.5rem;
      margin-bottom: 0.5rem;
    }}
    .ev-card-head h2, .ev-card-head h3 {{
      margin: 0;
      font-size: 1.12rem;
    }}
    .ev-sub-link {{
      font-weight: 500;
      font-size: 0.9rem;
      color: var(--muted);
    }}
    .ev-badge, .ev-chip {{
      display: inline-block;
      padding: 0.2rem 0.6rem;
      border-radius: 999px;
      font-size: 0.82rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.02em;
    }}
    .ev-chips {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      margin: 0.5rem 0;
    }}
    .is-pass {{ background: var(--pass-bg); color: var(--pass-ink); }}
    .is-fail {{ background: var(--fail-bg); color: var(--fail-ink); }}
    .is-neutral {{ background: var(--neutral-bg); color: var(--neutral-ink); }}
    .ev-summary {{ margin: 0.35rem 0 0.75rem; color: var(--muted); }}
    .ev-checklist, .ev-notes {{
      margin: 0.5rem 0 0.75rem;
      padding-left: 1.2rem;
    }}
    .ev-checklist li, .ev-notes li {{ margin: 0.3rem 0; }}
    .ev-alert {{
      background: var(--fail-bg);
      color: var(--fail-ink);
      border-radius: 10px;
      padding: 0.85rem 1rem;
      margin-top: 0.75rem;
    }}
    .ev-alert ul {{ margin: 0.35rem 0 0; padding-left: 1.2rem; }}
    .ev-section {{ margin-top: 1.5rem; }}
    .ev-section > h2 {{ font-size: 1.2rem; margin: 0 0 0.75rem; }}
    .ev-pair {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 0.9rem;
      margin-top: 0.75rem;
    }}
    .ev-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
      gap: 0.9rem;
    }}
    .ev-shot {{
      margin: 0;
      background: var(--surface-alt);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 0.6rem;
    }}
    .ev-shot figcaption {{
      font-size: 0.88rem;
      font-weight: 600;
      margin-bottom: 0.45rem;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 0.25rem;
    }}
    .ev-file {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.78rem;
      font-weight: 400;
      color: var(--muted);
    }}
    .ev-shot img {{
      display: block;
      width: 100%;
      height: auto;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg);
    }}
    .ev-placeholder {{
      padding: 2rem 1rem;
      text-align: center;
      color: var(--muted);
      font-size: 0.9rem;
      border: 1px dashed var(--border);
      border-radius: 6px;
    }}
    @media (max-width: 760px) {{
      .ev-pair {{ grid-template-columns: 1fr; }}
    }}
  </style>
  <script>
    (function () {{
      try {{
        var saved = localStorage.getItem("cwc_theme");
        var dark = saved ? saved === "dark" : window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
        document.documentElement.dataset.theme = dark ? "dark" : "light";
      }} catch (_) {{}}
    }})();
  </script>
</head>
<body>
  <main class="ev-wrap">
    <header class="ev-topbar">
      <h1>
        <span>Staging Evidence</span>
        <code>{_esc(short_sha)}</code>
        <span class="ev-badge {_badge_class(status)}">{_esc(status)}</span>
      </h1>
      <div class="ev-actions">
        <a class="ev-btn" href="/admin#releases">← Admin Releases</a>
        <button type="button" id="ev-theme-btn" class="ev-btn">Toggle theme</button>
      </div>
    </header>

    <div class="ev-meta">
      {"".join(meta_items)}
    </div>

    <section class="ev-card">
      <div class="ev-card-head">
        <h2>End-to-End Summary</h2>
        <span class="ev-badge {_badge_class(e2e_status)}">{_esc(e2e_status)}</span>
      </div>
      {f'<p class="ev-summary">{_esc(e2e_summary)}</p>' if e2e_summary else ""}
      <div class="ev-chips">{"".join(metric_chips)}</div>
      {notes_html}
      {problems_html}
      <p class="ev-summary">Full commit: <code>{_esc(sha)}</code></p>
    </section>

    {('<section class="ev-section"><h2>Before &amp; After Comparisons</h2>' + "".join(comparison_html_parts) + "</section>") if comparison_html_parts else ""}

    <section class="ev-section">
      <h2>Issues in This Release</h2>
      {"".join(issue_sections) if issue_sections else '<p class="ev-summary">No individual issue entries were recorded in this report.</p>'}
    </section>

    {gallery_html}
  </main>
  <script>
    (function () {{
      var btn = document.getElementById("ev-theme-btn");
      function sync() {{
        var isDark = document.documentElement.dataset.theme === "dark";
        if (btn) btn.textContent = isDark ? "Light mode" : "Dark mode";
      }}
      sync();
      if (btn) {{
        btn.addEventListener("click", function () {{
          var next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
          document.documentElement.dataset.theme = next;
          try {{ localStorage.setItem("cwc_theme", next); }} catch (_) {{}}
          sync();
        }});
      }}
    }})();
  </script>
</body>
</html>
"""
