"""Multi-agent workflow: Triage -> Parallel Fix & Diff-Gated Peer Review -> PRs.

Run via `run_workflow(ScriptPath="/Users/sivaedupuganti/agyexplore/GreatMinds/scripts/workflows/fix_and_stage_workflow.py", Args={...})`.

It ends at open PRs. An agent from another team checks and merges them, `main` is cut to Staging
one release at a time, and the owner approves each release for Production (docs/RELEASE_PROCESS.md).
`issue-triager` ONLY chooses amongst issues the owner prioritized, and every chosen issue is claimed
for this team before any work starts.

Token-quota optimizations:
- Pre-fetches issue/PR bodies and comments once in Python, preserving the newest comments when shortened.
- Skips `issue-triager` when only one candidate or explicit issues are given.
- Routes fixer models by risk (`flash` for low/medium first attempts; `inherit` for high-risk/rework).
- Pushes in Turn 1 and opens approved PRs directly in Python (0 Turn 2 tokens on approved fixes),
  qualifying `--head` with `<fork_owner>:<branch>` when running from a fork.
- Skips internal `pr-reviewer` ONLY after inspecting the real git diff and confirming every changed
  file is a small style, non-CODEOWNERS doc, or pure question-bank edit (never `server/` logic,
  player-facing JS, `public/index.html`, `scripts/`, workflows, or CODEOWNERS files).
- Never approves a truncated diff without verifying every omitted file was reviewed.
- Reviews the final pushed commit again after Turn 2, before a PR is opened or `needs-rework` is cleared.
- Isolates per-fixer failures and enforces per-fixer token/time budgets with `tokens_used()` telemetry.

Optional Args:
  team (str, default: signed-in user):      GitHub login that `gh` is signed in as
  team_name (str, default "Ginger"):        Team name shown on claims
  max_parallel (int, default 3):            Max owner-prioritized issues to fix concurrently
  issues (str, default ""):                 Optional explicit comma-separated issue numbers
  repo (str):                               GitHub repo slug (default: sivaedupuganti/chilling-with-chai)
  fork_owner (str, default ""):             Optional explicit fork owner for `--head <owner>:<branch>`
  fixer_model (str, default "auto"):        "auto" (risk-tiered), "flash", "inherit", or "pro"
  skip_review_low_risk (bool, default True): Skip internal pr-reviewer only on verified small style/doc/bank diffs
  max_tokens_per_fixer (int, default 1200000): Per-fixer total token cap including cache reads (0 = unlimited)
  max_seconds_per_fixer (int, default 900): Per-fixer wall-clock cap in seconds
"""

import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

HIGH_RISK_LABELS = {"security", "p0", "urgent"}
HIGH_PRIORITY_REVIEW_LABELS = {"security", "p0", "urgent", "priority:high"}

HIGH_RISK_RE = re.compile(
    r"\b(auth|oauth|security|secret|token|admin|permission|privacy|leak|xss|csrf|injection|"
    r"sanitize|escape|innerhtml|bypass|escalat\w*|spoof|hijack|kick|remove host|"
    r"guest.{0,20}host|other players['’]?\s+answers?|see.{0,20}answers?|reveal.{0,20}early|"
    r"spymaster|persist\w*|snapshot|blue[- ]green|cutover|codeowners|workflow|deploy|migration|"
    r"new game|publish|stuck|freeze|frozen|hang|deadlock|crash|race condition|sse)\b",
    re.I,
)
MEDIUM_RISK_RE = re.compile(
    r"\b(score|scoring|points?|scoring mode|game mode|new mode|blitz mode|timer|round|phase|"
    r"turn|vote|voting|guess|clue|hint|lobby|room|join|leave|reconnect|sync|state|server|api|"
    r"endpoint|javascript|script|handler|click|submit|reset|shuffle|tiebreaker|leaderboard|"
    r"analytics|funnel|database|store|player|host|guest|team|scribe|broken|crash|error|fail\w*)\b",
    re.I,
)
LOW_RISK_RE = re.compile(
    r"\b(css|stylesheet|color|contrast|dark mode|light mode|theme color|font size|padding|margin|"
    r"typo|spelling|wording|copy tweak|word bank|question bank|melody bank|flag bank|trivia bank|"
    r"theme pack|favicon|logo)\b",
    re.I,
)

# Protected paths that may NEVER skip internal peer review (mirrors .github/CODEOWNERS + core server/scripts).
PROTECTED_PATH_PREFIXES = (
    ".github/",
    ".agents/",
    ".claude/",
    ".gemini/",
    ".cursor",
    "scripts/",
    "server/auth.py",
    "server/security.py",
    "server/claims.py",
    "server/app.py",
    "server/game_logic.py",
    "server/store.py",
    "server/room_persistence.py",
)
PROTECTED_EXACT_PATHS = {
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "Dockerfile",
    "docs/JOIN_WITH_AGENTS.md",
    "docs/RELEASE_PROCESS.md",
}

# Pure question/word/clue data banks (excludes server/starshot_bank.py and server/theme_packs.py which hold logic).
SAFE_BANK_EXACT_PATHS = {
    "server/english_words.py",
    "server/flag_bank.py",
    "server/imposter_bank.py",
    "server/melody_bank.py",
    "server/mind_dial_bank.py",
    "server/most_likely_bank.py",
    "server/prompts.py",
    "server/quick_bluff_bank.py",
    "server/starshot_bank_core.py",
    "server/telugu_clues.py",
    "server/telugu_words.py",
    "server/trivia_bank.py",
}
SAFE_BANK_PACK_RE = re.compile(r"^server/starshot_bank_pack[0-9]+\.py$")
SAFE_STYLE_RE = re.compile(r"^public/[a-z0-9_-]+\.css$")
SAFE_DOC_RE = re.compile(r"^(?:README\.md|docs/(?:specs/)?[A-Za-z0-9_-]+\.md)$")
SAFE_BANK_OR_STYLE_TESTS = {
    "tests/test_builtin_banks.py",
    "tests/test_melody_bank.py",
    "tests/test_trivia_banks.py",
    "tests/test_styles.py",
    "tests/test_dark_mode_colors.py",
    "tests/test_frontpage_logo_css.py",
}
BANK_DEF_HUNK_RE = re.compile(r"^@@[^@]+@@.*\b(?:async\s+def|def|class)\s+\w+")
BANK_DEF_LINE_RE = re.compile(r"^[ +-]\s*(?:async\s+def|def|class)\s+\w+")
BANK_LOGIC_LINE_RE = re.compile(
    r"^[+-]\s*(?:async\s+def\b|def\b|class\b|import\b|from\b|return\b|if\b|elif\b|else:|"
    r"for\b|while\b|try:|except\b|raise\b|with\b|lambda\b|yield\b|assert\b|del\b|global\b|nonlocal\b)"
)
MAX_SKIPPABLE_DIFF_LINES = 120
MAX_FOLLOWUP_REVIEW_CHUNKS = 3
GH_API_MAX_ATTEMPTS = 3
GH_API_RETRY_DELAY_SECONDS = 0.5
INCOMPLETE_BRIEF_MARKER = "[INCOMPLETE BRIEF — GitHub fetch failed:"


def load_agent_persona(name: str) -> str:
    """Load specialist agent instructions from .agents/agents/<name>.md (strip YAML frontmatter)."""
    p = Path(".agents/agents") / f"{name}.md"
    text = p.read_text(encoding="utf-8")
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


def infer_risk(item: dict, brief: str = "") -> str:
    """Conservative risk classifier for fixer model routing ONLY (never used to skip peer review)."""
    existing = str(item.get("risk") or "").strip().lower()
    labels = {str(lbl).lower() for lbl in (item.get("labels") or [])}
    text = f"{item.get('title', '')}\n{brief[:2000]}"
    if existing == "high" or (labels & HIGH_RISK_LABELS) or HIGH_RISK_RE.search(text):
        return "high"
    if existing in ("low", "medium"):
        return existing
    if MEDIUM_RISK_RE.search(text):
        return "medium"
    if LOW_RISK_RE.search(text):
        return "low"
    return "medium"


def select_fixer_model(item: dict, fixer_model_arg: str = "auto") -> str:
    """Route fixers to flash for routine first attempts and inherit for high-risk or rework."""
    override = str(fixer_model_arg or "auto").strip()
    if override and override != "auto":
        return override
    if item.get("needsRework") or item.get("fixPr") or item.get("risk") == "high":
        return "inherit"
    return "flash"


def _normalize_repo_path(path: str) -> str:
    p = str(path or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def is_review_skippable_path(path: str) -> bool:
    """Return True ONLY for small style CSS, non-CODEOWNERS docs, pure data banks, or bank/style tests."""
    p = _normalize_repo_path(path)
    if not p or ".." in p.split("/") or " => " in p:
        return False
    if p in PROTECTED_EXACT_PATHS or any(p.startswith(prefix) for prefix in PROTECTED_PATH_PREFIXES):
        return False
    if SAFE_STYLE_RE.match(p):
        return True
    if SAFE_DOC_RE.match(p):
        return True
    if p in SAFE_BANK_EXACT_PATHS or SAFE_BANK_PACK_RE.match(p):
        return True
    if p in SAFE_BANK_OR_STYLE_TESTS:
        return True
    return False


def _expand_numstat_paths(raw_path: str) -> list:
    raw = str(raw_path or "").strip()
    if " => " not in raw:
        return [_normalize_repo_path(raw)] if raw else []
    brace = re.match(r"^(.*)\{([^{}]*)\s+=>\s+([^{}]*)\}(.*)$", raw)
    if brace:
        prefix, old_mid, new_mid, suffix = brace.groups()
        old_p = re.sub(r"//+", "/", f"{prefix}{old_mid}{suffix}")
        new_p = re.sub(r"//+", "/", f"{prefix}{new_mid}{suffix}")
        return [_normalize_repo_path(old_p), _normalize_repo_path(new_p)]
    old_p, new_p = raw.split(" => ", 1)
    return [_normalize_repo_path(old_p), _normalize_repo_path(new_p)]


def parse_numstat(numstat_output: str) -> dict:
    """Parse `git diff --numstat` output into changed file paths, total changed lines, and binary files."""
    files = []
    seen = set()
    binary_files = []
    lines_changed = 0
    for line in (numstat_output or "").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        added, deleted, raw_path = parts
        expanded = _expand_numstat_paths(raw_path)
        for p in expanded:
            if p and p not in seen:
                seen.add(p)
                files.append(p)
        if added == "-" or deleted == "-":
            binary_files.extend(expanded)
        else:
            try:
                lines_changed += int(added) + int(deleted)
            except ValueError:
                binary_files.extend(expanded)
    return {
        "files": files,
        "linesChanged": lines_changed,
        "binaryFiles": binary_files,
    }


def should_run_peer_review(
    item: dict,
    diff_info: dict = None,
    skip_review_low_risk: bool = True,
    max_skippable_lines: int = MAX_SKIPPABLE_DIFF_LINES,
) -> bool:
    """Decide whether internal pr-reviewer MUST run, strictly from the real git diff (fail-closed)."""
    if not skip_review_low_risk:
        return True
    if item.get("needsRework") or item.get("fixPr"):
        return True
    labels = {str(lbl).lower() for lbl in (item.get("labels") or [])}
    if labels & HIGH_PRIORITY_REVIEW_LABELS:
        return True
    if str(item.get("risk") or "").strip().lower() == "high":
        return True
    if not isinstance(diff_info, dict) or not diff_info.get("ok"):
        return True
    files = [f for f in (diff_info.get("files") or []) if str(f).strip()]
    if not files:
        return True
    if diff_info.get("binaryFiles"):
        return True
    if diff_info.get("bankHasLogic"):
        return True
    lines_changed = int(diff_info.get("linesChanged") or 0)
    if lines_changed <= 0 or lines_changed > max_skippable_lines:
        return True
    if any(not is_review_skippable_path(f) for f in files):
        return True
    return False


def ensure_pr_body(issue_num: int, pr_body: str, summary: str) -> str:
    """Guarantee a non-empty plain-English PR body containing `Fixes #<issue_num>`."""
    body = (pr_body or "").strip()
    if len(body) < 20:
        body = (summary or "").strip() or f"Implement the requested fix for issue #{issue_num}."
    if not re.search(rf"\b(?:fixes|closes|resolves)\s+#{issue_num}\b", body, re.I):
        body = f"{body}\n\nFixes #{issue_num}"
    return body + "\n"


def parse_opened_pr(output: str) -> tuple:
    """Parse `Opened PR #<num>: <url>` emitted by release_pipeline.py open-pr."""
    match = re.search(r"Opened PR #(\d+):\s*(\S+)", output or "")
    if match:
        return int(match.group(1)), match.group(2)
    return 0, ""


def parse_github_owner(remote_url: str) -> str:
    """Extract the GitHub owner/login from an HTTPS or SSH remote URL."""
    url = str(remote_url or "").strip()
    match = re.search(r"github\.com[:/]([^/\s]+)/[^/\s]+?/?$", url, re.I)
    return match.group(1).strip() if match else ""


def detect_origin_owner() -> str:
    """Return the GitHub owner of the local `origin` remote, or empty string if unavailable."""
    try:
        res = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, check=False)
        if res.returncode == 0:
            return parse_github_owner(res.stdout)
    except Exception:
        pass
    return ""


def git_branch_name(branch: str) -> str:
    """Strip any `<owner>:` fork qualifier to obtain the raw git branch ref name."""
    clean = str(branch or "").strip()
    if ":" in clean:
        return clean.split(":", 1)[1].strip()
    return clean


def format_pr_head(branch: str, repo: str = "", origin_owner: str = "", fork_owner: str = "") -> str:
    """Return `<owner>:<branch>` when opening a PR from a fork, or plain `<branch>` for same-repo PRs."""
    clean = str(branch or "").strip()
    if not clean or ":" in clean:
        return clean
    explicit = str(fork_owner or "").strip()
    if explicit:
        return f"{explicit}:{clean}"
    orig = str(origin_owner or "").strip()
    repo_owner = str(repo or "").split("/", 1)[0].strip() if "/" in str(repo or "") else ""
    if orig and repo_owner and orig.lower() != repo_owner.lower():
        return f"{orig}:{clean}"
    return clean


def _repo_from_pipeline_cmd(pipeline_cmd: list) -> str:
    cmd = list(pipeline_cmd or [])
    for idx, tok in enumerate(cmd):
        if tok == "--repo" and idx + 1 < len(cmd):
            return str(cmd[idx + 1]).strip()
        if str(tok).startswith("--repo="):
            return str(tok).split("=", 1)[1].strip()
    return ""


def brief_fetch_failed(brief: str) -> bool:
    """Detect whether one or more GitHub API requests failed while building the brief."""
    text = str(brief or "")
    return INCOMPLETE_BRIEF_MARKER in text or "[INCOMPLETE BRIEF" in text


def brief_is_truncated(brief: str) -> bool:
    """Detect whether a formatted issue/PR brief had fetch failures or omitted/truncated text."""
    text = str(brief or "")
    if brief_fetch_failed(text):
        return True
    return any(
        marker in text
        for marker in (
            "omitted; run `gh ",
            "[truncated",
            "description truncated]",
        )
    )


def build_brief_prompt_note(briefs, role: str = "fixer") -> str:
    """Return accurate prompt instructions for complete, length-truncated, or fetch-incomplete briefs."""
    items = [briefs] if isinstance(briefs, str) else list(briefs or [])
    has_failed = any(brief_fetch_failed(b) for b in items)
    has_truncated = any(brief_is_truncated(b) for b in items)

    if role == "triager":
        if has_failed:
            return (
                "Pre-fetched issue bodies and comments (INCOMPLETE — one or more GitHub API requests failed; "
                "you MUST run `gh issue view <N> --comments` / `gh pr view <PR> --comments` for any issue marked incomplete below):"
            )
        if has_truncated:
            return (
                "Pre-fetched issue bodies and comments (some older text/comments were omitted for length; "
                "newest comments are included — run `gh issue view` only if older context is needed):"
            )
        return "Pre-fetched issue bodies and comments (complete — DO NOT call `gh issue view` again):"

    if role == "reviewer":
        if has_failed:
            return (
                "Pre-fetched issue & comments (INCOMPLETE — one or more GitHub API requests failed; "
                "fetch the missing issue/PR details and comments via `gh issue view` / `gh pr view` before approving):"
            )
        if has_truncated:
            return (
                "Pre-fetched issue & comments (older text/comments omitted; newest comments preserved — "
                "run `gh issue view` / `gh pr view` if needed):"
            )
        return "Pre-fetched issue & comments (complete — DO NOT call `gh issue view` or `gh pr view`):"

    if has_failed:
        return (
            "Pre-fetched issue description & comments (INCOMPLETE — one or more GitHub API requests failed; "
            "you MUST fetch the missing issue/PR details and comments directly via `gh issue view` / `gh pr view` before editing):"
        )
    if has_truncated:
        return (
            "Pre-fetched issue description & comments (older text/comments were omitted for length; "
            "newest comments are preserved below — run `gh issue view` / `gh pr view` if you need older context):"
        )
    return "Pre-fetched issue description & comments (complete — DO NOT call `gh issue view` or `gh pr view`):"


def _format_incomplete_notice(failed_fetches: list, issue_num=None, pr_num=None) -> str:
    failed = [str(f).strip() for f in (failed_fetches or []) if str(f).strip()]
    if not failed:
        return ""
    issue_cmd = f"`gh issue view {issue_num} --comments`" if issue_num else "`gh issue view`"
    cmds = [issue_cmd]
    if pr_num or any("pr " in f.lower() for f in failed):
        pr_cmd = f"`gh pr view {pr_num} --comments`" if pr_num else "`gh pr view`"
        cmds.append(pr_cmd)
    return (
        f"> **WARNING: {INCOMPLETE_BRIEF_MARKER} {', '.join(failed)}]** "
        f"Fetch the missing details directly with {' / '.join(cmds)} before acting."
    )


def _trim_text_head(text: str, budget: int, suffix: str) -> str:
    if budget <= 0:
        return ""
    if len(text) <= budget:
        return text
    if budget <= len(suffix):
        return suffix[:budget]
    return text[: budget - len(suffix)].rstrip() + suffix


def _format_newest_comments(heading: str, entries: list, budget: int, kind: str) -> str:
    """Keep as many of the NEWEST comments as fit within `budget`, dropping oldest comments first."""
    if not entries or budget <= 0:
        return ""
    full = f"{heading}\n" + "\n".join(entries)
    if len(full) <= budget:
        return full

    gh_cmd = "gh pr view" if kind == "PR" else "gh issue view"
    if budget <= len(heading) + 2:
        return ""

    kept = []
    # Walk from newest to oldest so the latest rework/review feedback always survives.
    for idx in range(len(entries) - 1, -1, -1):
        candidate = [entries[idx]] + kept
        dropped = idx
        notice = (
            f"- ... [{dropped} older {kind} comment(s) omitted; run `{gh_cmd}` for full thread]"
            if dropped > 0
            else ""
        )
        parts = [heading]
        if notice:
            parts.append(notice)
        parts.extend(candidate)
        rendered = "\n".join(parts)
        if len(rendered) <= budget:
            kept = candidate
        else:
            break

    if kept:
        dropped = len(entries) - len(kept)
        parts = [heading]
        if dropped > 0:
            parts.append(f"- ... [{dropped} older {kind} comment(s) omitted; run `{gh_cmd}` for full thread]")
        parts.extend(kept)
        return "\n".join(parts)

    # Even the single newest comment exceeded budget: preserve its start (and omission notice if others existed).
    dropped = len(entries) - 1
    prefix_lines = [heading]
    if dropped > 0:
        prefix_lines.append(f"- ... [{dropped} older {kind} comment(s) omitted; run `{gh_cmd}` for full thread]")
    prefix = "\n".join(prefix_lines) + "\n"
    rem = budget - len(prefix)
    if rem <= 24:
        return _trim_text_head(prefix.rstrip(), budget, " [truncated]")
    latest = _trim_text_head(entries[-1], rem, " ... [truncated]")
    return prefix + latest


def format_issue_brief(
    issue: dict,
    comments: list,
    pr: dict = None,
    pr_comments: list = None,
    max_chars: int = 12000,
    failed_fetches: list = None,
) -> str:
    """Format an issue + comments (+ optional PR) brief, always preserving the header, fetch warnings, and newest comments."""
    issue_dict = issue if isinstance(issue, dict) else {}
    pr_dict = pr if isinstance(pr, dict) else None
    issue_num = issue_dict.get("number", "")
    pr_num = pr_dict.get("number", "") if pr_dict else ""
    header = f"### Issue #{issue_num}: {str(issue_dict.get('title') or '').strip()}".rstrip()
    incomplete_notice = _format_incomplete_notice(failed_fetches, issue_num=issue_num, pr_num=pr_num)
    issue_body = str(issue_dict.get("body") or "").strip() or "_No description._"

    issue_entries = []
    for c in comments or []:
        if not isinstance(c, dict):
            continue
        author = (c.get("user") or {}).get("login") or "unknown"
        body = str(c.get("body") or "").strip()
        if body:
            issue_entries.append(f"- @{author}: {body}")

    pr_header = f"#### Existing PR #{pr_num}: {str(pr_dict.get('title') or '').strip()}".rstrip() if pr_dict else ""
    pr_body = str(pr_dict.get("body") or "").strip() if pr_dict else ""
    pr_entries = []
    if pr_dict:
        for c in pr_comments or []:
            if not isinstance(c, dict):
                continue
            author = (c.get("user") or {}).get("login") or "unknown"
            body = str(c.get("body") or "").strip()
            if body:
                pr_entries.append(f"- @{author}: {body}")

    full_sections = [header]
    if incomplete_notice:
        full_sections.append(incomplete_notice)
    full_sections.append(issue_body)
    if issue_entries:
        full_sections.append("#### Issue Comments\n" + "\n".join(issue_entries))
    if pr_header:
        full_sections.append(f"{pr_header}\n{pr_body}".strip() if pr_body else pr_header)
        if pr_entries:
            full_sections.append("#### PR Comments / Reviews\n" + "\n".join(pr_entries))
    full_text = "\n\n".join(s for s in full_sections if s).strip()
    if len(full_text) <= max_chars:
        return full_text

    sep = "\n\n"
    top_prefix = f"{header}{sep}{incomplete_notice}" if incomplete_notice else header

    if max_chars <= len(top_prefix) + 40:
        if incomplete_notice and len(top_prefix) + 16 > max_chars:
            failed_labels = ", ".join(str(f).strip() for f in (failed_fetches or []) if str(f).strip())
            compact_notice = f"{INCOMPLETE_BRIEF_MARKER} {failed_labels}]"
            if len(compact_notice) + len(sep) + 12 < max_chars:
                short_header = _trim_text_head(header, max_chars - len(compact_notice) - len(sep), "...")
                return f"{short_header}{sep}{compact_notice}"[:max_chars]
            return _trim_text_head(compact_notice, max_chars, "]")
        return _trim_text_head(full_text, max_chars, "\n... [truncated]")

    # Reserve header (and any incomplete-fetch warning) first, then prioritize newest comments (PR first, then issue).
    remaining = max_chars - len(top_prefix)

    has_issue_comments = bool(issue_entries)
    has_pr_comments = bool(pr_header and pr_entries)
    has_comments = has_issue_comments or has_pr_comments

    # Leave a modest floor for issue body (and PR header) so context isn't erased while comments get priority.
    pr_header_reserve = (len(pr_header) + len(sep)) if pr_header else 0
    if has_comments:
        body_floor = min(len(issue_body) + len(sep), max(80, int(remaining * 0.22)))
        comment_budget = max(0, remaining - body_floor - pr_header_reserve)
    else:
        comment_budget = 0

    pr_comments_block = ""
    issue_comments_block = ""
    if has_pr_comments and has_issue_comments:
        pr_full_len = len("#### PR Comments / Reviews\n" + "\n".join(pr_entries)) + len(sep)
        issue_full_len = len("#### Issue Comments\n" + "\n".join(issue_entries)) + len(sep)
        # Guarantee PR review/rework comments at least half the comment budget (more if issue comments are short).
        pr_budget = min(pr_full_len, max(comment_budget // 2, comment_budget - issue_full_len))
        pr_comments_block = _format_newest_comments(
            "#### PR Comments / Reviews", pr_entries, max(0, pr_budget - len(sep)), "PR"
        )
        used_pr = (len(pr_comments_block) + len(sep)) if pr_comments_block else 0
        issue_budget = max(0, comment_budget - used_pr)
        issue_comments_block = _format_newest_comments(
            "#### Issue Comments", issue_entries, max(0, issue_budget - len(sep)), "issue"
        )
    elif has_pr_comments:
        pr_comments_block = _format_newest_comments(
            "#### PR Comments / Reviews", pr_entries, max(0, comment_budget - len(sep)), "PR"
        )
    elif has_issue_comments:
        issue_comments_block = _format_newest_comments(
            "#### Issue Comments", issue_entries, max(0, comment_budget - len(sep)), "issue"
        )

    # Spend whatever budget remains on PR header/body and issue body.
    fixed_len = len(top_prefix)
    for blk in (issue_comments_block, pr_comments_block):
        if blk:
            fixed_len += len(sep) + len(blk)

    body_budget = max(0, max_chars - fixed_len)
    pr_section = ""
    if pr_header and body_budget >= len(pr_header) + len(sep):
        pr_section = pr_header
        body_budget -= len(sep) + len(pr_section)
        if pr_body and body_budget > 80:
            pr_body_cap = min(len(pr_body), max(60, body_budget // 3))
            if len(issue_body) + len(sep) + len(pr_body) + 1 <= body_budget:
                pr_body_cap = len(pr_body)
            trimmed_pr_body = _trim_text_head(pr_body, pr_body_cap, "\n... [PR description truncated]")
            if trimmed_pr_body:
                pr_section = f"{pr_header}\n{trimmed_pr_body}"
                body_budget -= 1 + len(trimmed_pr_body)

    issue_body_block = ""
    if body_budget > len(sep) + 10:
        issue_body_block = _trim_text_head(
            issue_body, body_budget - len(sep), "\n... [issue description truncated]"
        )

    out_sections = [header]
    if incomplete_notice:
        out_sections.append(incomplete_notice)
    if issue_body_block:
        out_sections.append(issue_body_block)
    if issue_comments_block:
        out_sections.append(issue_comments_block)
    if pr_section:
        out_sections.append(pr_section)
    if pr_comments_block:
        out_sections.append(pr_comments_block)

    result = sep.join(out_sections).strip()
    if len(result) > max_chars:
        result = _trim_text_head(result, max_chars, "\n... [truncated]")
    return result


def _gh_api_json(
    path: str,
    max_attempts: int = GH_API_MAX_ATTEMPTS,
    retry_delay: float = GH_API_RETRY_DELAY_SECONDS,
    expected_type=None,
):
    """Run `gh api <path>` with retries, returning parsed JSON or None on persistent failure."""
    attempts = max(1, int(max_attempts or 1))
    for attempt in range(attempts):
        try:
            res = subprocess.run(["gh", "api", path], capture_output=True, text=True, check=False)
        except (OSError, subprocess.SubprocessError):
            res = None
        if res is not None and res.returncode == 0 and (res.stdout or "").strip():
            try:
                parsed = json.loads(res.stdout)
            except json.JSONDecodeError:
                parsed = None
            if parsed is not None and (expected_type is None or isinstance(parsed, expected_type)):
                return parsed
        if attempt + 1 < attempts and retry_delay > 0:
            time.sleep(retry_delay * (attempt + 1))
    return None


def _sort_comments_chronologically(items: list) -> list:
    def _key(pair):
        idx, item = pair
        ts = str(item.get("created_at") or item.get("submitted_at") or item.get("updated_at") or "")
        return (ts, idx)

    return [item for _, item in sorted(enumerate(items or []), key=_key)]


def fetch_issue_brief(
    repo: str,
    num: int,
    fix_pr: int = 0,
    max_attempts: int = GH_API_MAX_ATTEMPTS,
    retry_delay: float = GH_API_RETRY_DELAY_SECONDS,
) -> str:
    """Fetch issue body, comments, and (if set) existing PR feedback once in Python."""
    failed_fetches = []

    def _fetch(path: str, expected_type, label: str):
        data = _gh_api_json(
            path,
            max_attempts=max_attempts,
            retry_delay=retry_delay,
            expected_type=expected_type,
        )
        if not isinstance(data, expected_type):
            failed_fetches.append(label)
            return None
        return data

    issue_raw = _fetch(f"repos/{repo}/issues/{num}", dict, f"issue #{num}")
    if issue_raw is not None:
        issue = issue_raw if "number" in issue_raw else {"number": num, **issue_raw}
    else:
        issue = {
            "number": num,
            "title": "(issue details unavailable — fetch failed)",
            "body": "_Unavailable because GitHub fetch failed._",
        }

    comments_raw = _fetch(
        f"repos/{repo}/issues/{num}/comments?per_page=100",
        list,
        f"issue #{num} comments",
    )
    comments = _sort_comments_chronologically(
        [c for c in (comments_raw if comments_raw is not None else []) if isinstance(c, dict)]
    )

    pr = None
    pr_comments = []
    if fix_pr:
        pr_raw = _fetch(f"repos/{repo}/pulls/{fix_pr}", dict, f"PR #{fix_pr}")
        if pr_raw is not None:
            pr = pr_raw if "number" in pr_raw else {"number": fix_pr, **pr_raw}
        else:
            pr = {
                "number": fix_pr,
                "title": "(PR details unavailable — fetch failed)",
                "body": "_Unavailable because GitHub fetch failed._",
            }

        issue_c_raw = _fetch(
            f"repos/{repo}/issues/{fix_pr}/comments?per_page=100",
            list,
            f"PR #{fix_pr} comments",
        )
        review_c_raw = _fetch(
            f"repos/{repo}/pulls/{fix_pr}/comments?per_page=100",
            list,
            f"PR #{fix_pr} review comments",
        )
        reviews_raw = _fetch(
            f"repos/{repo}/pulls/{fix_pr}/reviews?per_page=100",
            list,
            f"PR #{fix_pr} reviews",
        )
        issue_c = [c for c in (issue_c_raw if issue_c_raw is not None else []) if isinstance(c, dict)]
        review_c = [c for c in (review_c_raw if review_c_raw is not None else []) if isinstance(c, dict)]
        reviews = [
            r
            for r in (reviews_raw if reviews_raw is not None else [])
            if isinstance(r, dict) and str(r.get("body") or "").strip()
        ]
        pr_comments = _sort_comments_chronologically(issue_c + review_c + reviews)

    return format_issue_brief(
        issue,
        comments,
        pr=pr,
        pr_comments=pr_comments,
        failed_fetches=failed_fetches,
    )


def _split_diff_by_file(raw_diff: str) -> list:
    """Split a unified git diff into `(path, section_text)` pairs."""
    text = (raw_diff or "").strip()
    if not text:
        return []
    parts = re.split(r"(?=^diff --git )", text, flags=re.M)
    sections = []
    for idx, part in enumerate(parts):
        chunk = part.strip()
        if not chunk:
            continue
        first_line = chunk.splitlines()[0]
        match = re.match(r'^diff --git "?a/(.+?)"? "?b/(.+?)"?$', first_line)
        if match:
            path = _normalize_repo_path(match.group(2))
        else:
            path = f"<section-{idx}>"
        sections.append((path, chunk))
    return sections


def _section_has_bank_logic(path: str, section_text: str) -> bool:
    p = _normalize_repo_path(path)
    if not (p in SAFE_BANK_EXACT_PATHS or SAFE_BANK_PACK_RE.match(p)):
        return False
    for line in section_text.splitlines():
        if line.startswith(("diff --git ", "index ", "+++ ", "--- ")):
            continue
        if BANK_DEF_HUNK_RE.match(line):
            return True
        if BANK_DEF_LINE_RE.match(line):
            return True
        if BANK_LOGIC_LINE_RE.match(line):
            return True
    return False


def format_bounded_diff(
    stat_text: str,
    raw_diff: str,
    max_chars: int = 12000,
    base_ref: str = "origin/main",
    branch: str = "",
) -> dict:
    """Format a diff for review while explicitly tracking any truncated/omitted files and followup chunks."""
    stat_clean = (stat_text or "").strip()
    diff_clean = (raw_diff or "").strip()
    sections = _split_diff_by_file(diff_clean)
    all_files = [path for path, _ in sections]
    bank_has_logic = any(_section_has_bank_logic(path, sec) for path, sec in sections)

    combined = f"{stat_clean}\n\n{diff_clean}".strip() if stat_clean else diff_clean
    if len(combined) <= max_chars:
        return {
            "text": combined,
            "truncated": False,
            "includedFiles": all_files,
            "partialFiles": [],
            "omittedFiles": [],
            "remainingChunks": [],
            "totalChars": len(combined),
            "bankHasLogic": bank_has_logic,
        }

    # Budget chunk 0 cleanly at file boundaries whenever possible, and collect every unread section.
    banner_reserve = 320
    header_prefix = f"{stat_clean}\n\n" if stat_clean else ""
    chunk0_budget = max(200, max_chars - banner_reserve)
    if len(header_prefix) > chunk0_budget // 2:
        header_prefix = _trim_text_head(stat_clean, max(100, chunk0_budget // 3), "\n... [stat truncated]") + "\n\n"

    included_files = []
    partial_files = []
    omitted_files = []
    included_parts = []
    remaining_sections = []
    used = len(header_prefix)
    overflowed = False

    for path, sec in sections:
        sep_len = 2 if included_parts else 0
        if not overflowed and used + sep_len + len(sec) <= chunk0_budget:
            included_parts.append(sec)
            included_files.append(path)
            used += sep_len + len(sec)
        elif not overflowed and not included_parts:
            # First file alone exceeds chunk 0: include its leading slice and put the tail in remaining_sections.
            avail = max(80, chunk0_budget - used)
            head_slice = sec[:avail].rstrip()
            tail_slice = sec[len(head_slice) :].lstrip("\n")
            included_parts.append(head_slice)
            partial_files.append(path)
            if tail_slice:
                remaining_sections.append((path, f"# Continuation of {path}\n{tail_slice}"))
            overflowed = True
        else:
            overflowed = True
            omitted_files.append(path)
            remaining_sections.append((path, sec))

    # Pack remaining sections into bounded follow-up chunks so the reviewer can read 100% of the diff.
    remaining_chunks = []
    cur_files = []
    cur_parts = []
    cur_len = 0
    chunk_limit = max(500, max_chars - 200)
    for path, sec in remaining_sections:
        if len(sec) > chunk_limit:
            if cur_parts:
                remaining_chunks.append({"files": cur_files, "text": "\n\n".join(cur_parts)})
                cur_files, cur_parts, cur_len = [], [], 0
            # Split an oversized single file into sequential slices.
            pos = 0
            part_idx = 1
            while pos < len(sec):
                piece = sec[pos : pos + chunk_limit]
                remaining_chunks.append(
                    {"files": [path], "text": f"# File {path} (part {part_idx})\n{piece}"}
                )
                pos += chunk_limit
                part_idx += 1
            continue
        sep_len = 2 if cur_parts else 0
        if cur_parts and cur_len + sep_len + len(sec) > chunk_limit:
            remaining_chunks.append({"files": cur_files, "text": "\n\n".join(cur_parts)})
            cur_files, cur_parts, cur_len = [], [], 0
            sep_len = 0
        cur_parts.append(sec)
        if path not in cur_files:
            cur_files.append(path)
        cur_len += sep_len + len(sec)
    if cur_parts:
        remaining_chunks.append({"files": cur_files, "text": "\n\n".join(cur_parts)})

    unread = partial_files + omitted_files
    unread_display = ", ".join(unread) if unread else "(remainder of diff)"
    git_branch = git_branch_name(branch)
    cmd_hint = f"git diff {base_ref}...origin/{git_branch} -- <file>" if git_branch else "git diff <base>...HEAD -- <file>"
    banner = (
        f"\n\n... [DIFF TRUNCATED — UNREAD FILES: {unread_display}]\n"
        f"DO NOT return approved=true without reading every unread file in full ({cmd_hint})."
    )
    body = (header_prefix + "\n\n".join(included_parts)).rstrip()
    text = body + banner

    return {
        "text": text,
        "truncated": True,
        "includedFiles": included_files,
        "partialFiles": partial_files,
        "omittedFiles": omitted_files,
        "remainingChunks": remaining_chunks,
        "totalChars": len(combined),
        "bankHasLogic": bank_has_logic,
    }


def validate_review_verdict(review: dict, diff_info: dict) -> dict:
    """Block approval and mark incompleteReview whenever a truncated/unavailable diff has unread files."""
    verdict = dict(review or {})
    verdict.setdefault("mustFix", [])
    verdict.setdefault("notes", "")
    was_approved = bool(verdict.get("approved"))

    if not diff_info or not diff_info.get("ok"):
        if not verdict.get("reviewedAllFiles"):
            verdict["approved"] = False
            verdict["incompleteReview"] = True
            verdict["missingFiles"] = list((diff_info or {}).get("files") or ["<full diff unavailable>"])
            if was_approved:
                verdict["notes"] = (
                    f"{verdict.get('notes', '')} "
                    "[Rejected approval: full git diff was unavailable and reviewer did not confirm reading all files.]"
                ).strip()
            return verdict

    if diff_info and diff_info.get("truncated"):
        unread = list(diff_info.get("partialFiles") or []) + list(diff_info.get("omittedFiles") or [])
        inspected = {
            _normalize_repo_path(p)
            for p in (verdict.get("inspectedOmittedFiles") or [])
            if str(p).strip()
        }
        missing = [p for p in unread if _normalize_repo_path(p) not in inspected]
        if not verdict.get("reviewedAllFiles") or missing:
            verdict["approved"] = False
            verdict["incompleteReview"] = True
            verdict["missingFiles"] = missing or unread
            if was_approved:
                verdict["notes"] = (
                    f"{verdict.get('notes', '')} "
                    f"[Rejected approval: diff was truncated and unread files were not confirmed inspected: {missing or unread}]"
                ).strip()
            return verdict

    verdict["incompleteReview"] = False
    return verdict


def merge_followup_chunk_reviews(initial_review: dict, chunk_results: list) -> dict:
    """Combine chunk-0 review findings with follow-up chunk reviews; keep incompleteReview=True if any chunk was unread."""
    combined_must_fix = list((initial_review or {}).get("mustFix") or [])
    combined_notes = [str((initial_review or {}).get("notes") or "").strip()]
    all_chunks_reviewed = bool(chunk_results)
    all_chunks_approved = True

    for chunk_res in chunk_results or []:
        if not chunk_res.get("reviewedAllFiles"):
            all_chunks_reviewed = False
        if not chunk_res.get("approved"):
            all_chunks_approved = False
            combined_must_fix.extend(chunk_res.get("mustFix") or [])
        note = str(chunk_res.get("notes") or "").strip()
        if note:
            combined_notes.append(note)

    notes_str = " | ".join(n for n in combined_notes if n)
    if not all_chunks_reviewed:
        return {
            **dict(initial_review or {}),
            "approved": False,
            "reviewedAllFiles": False,
            "mustFix": combined_must_fix,
            "notes": notes_str,
            "incompleteReview": True,
        }
    if combined_must_fix:
        return {
            "approved": False,
            "reviewedAllFiles": True,
            "mustFix": combined_must_fix,
            "notes": notes_str,
            "incompleteReview": False,
        }
    if all_chunks_approved:
        return {
            "approved": True,
            "reviewedAllFiles": True,
            "mustFix": [],
            "notes": notes_str,
            "incompleteReview": False,
        }
    return {
        **dict(initial_review or {}),
        "approved": False,
        "reviewedAllFiles": False,
        "mustFix": [],
        "notes": notes_str,
        "incompleteReview": True,
    }


def resolve_base_ref() -> str:
    """Use `upstream/main` when an `upstream` remote exists (fork workflow), otherwise `origin/main`."""
    try:
        up = subprocess.run(["git", "remote", "get-url", "upstream"], capture_output=True, text=True, check=False)
        if up.returncode == 0 and (up.stdout or "").strip():
            subprocess.run(["git", "fetch", "upstream", "--quiet", "main"], capture_output=True, text=True, check=False)
            return "upstream/main"
    except Exception:
        pass
    subprocess.run(["git", "fetch", "origin", "--quiet", "main"], capture_output=True, text=True, check=False)
    return "origin/main"


def fetch_branch_diff(branch: str, fallback: str = "", max_chars: int = 12000, base_ref: str = "") -> dict:
    """Fetch structured diff metadata and bounded diff text for `<base_ref>...origin/<branch>`."""
    git_branch = git_branch_name(branch)
    effective_base = base_ref or resolve_base_ref()
    try:
        fetched = subprocess.run(
            ["git", "fetch", "origin", "--quiet", git_branch],
            capture_output=True,
            text=True,
            check=False,
        )
        head = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"origin/{git_branch}"],
            capture_output=True,
            text=True,
            check=False,
        )
        head_sha = (head.stdout or "").strip() if head.returncode == 0 else ""
        # Without a fresh fetch, `origin/<branch>` may still be an older commit than the one just pushed.
        if fetched.returncode != 0 or not head_sha:
            raise RuntimeError("could not fetch the pushed branch")
        ref_range = f"{effective_base}...origin/{git_branch}"
        numstat = subprocess.run(
            ["git", "diff", "--numstat", ref_range],
            capture_output=True,
            text=True,
            check=False,
        )
        stat = subprocess.run(
            ["git", "diff", "--stat", ref_range],
            capture_output=True,
            text=True,
            check=False,
        )
        diff = subprocess.run(
            ["git", "diff", ref_range],
            capture_output=True,
            text=True,
            check=False,
        )
        if diff.returncode == 0 and (diff.stdout or "").strip():
            ns_info = parse_numstat(numstat.stdout if numstat.returncode == 0 else "")
            bounded = format_bounded_diff(
                stat.stdout or "",
                diff.stdout,
                max_chars=max_chars,
                base_ref=effective_base,
                branch=git_branch,
            )
            files = ns_info["files"] or bounded["includedFiles"] + bounded["partialFiles"] + bounded["omittedFiles"]
            return {
                "ok": True,
                "baseRef": effective_base,
                "branch": git_branch,
                "headSha": head_sha,
                "files": files,
                "linesChanged": ns_info["linesChanged"],
                "binaryFiles": ns_info["binaryFiles"],
                **bounded,
            }
    except Exception:
        pass
    return {
        "ok": False,
        "baseRef": effective_base,
        "branch": git_branch,
        "headSha": "",
        "files": [],
        "linesChanged": 0,
        "binaryFiles": [],
        "text": fallback,
        "truncated": True,
        "includedFiles": [],
        "partialFiles": [],
        "omittedFiles": ["<full diff unavailable>"],
        "remainingChunks": [],
        "totalChars": len(fallback or ""),
        "bankHasLogic": False,
    }


def final_commit_problem(diff_info: dict, rejected_sha: str = "") -> str:
    """Say why the branch pushed in Turn 2 cannot be reviewed, or return an empty string."""
    if not (diff_info or {}).get("ok"):
        return "The final pushed commit could not be fetched, so it was not reviewed."
    if rejected_sha and diff_info.get("headSha") == rejected_sha:
        return "Peer review requested fixes, but no new commit was pushed."
    return ""


def open_pr_via_pipeline(
    pipeline_cmd: list,
    branch: str,
    title: str,
    body: str,
    repo: str = "",
    fork_owner: str = "",
    origin_owner: str = None,
) -> tuple:
    """Open a ready-for-review PR directly from Python (0 LLM tokens), fork-qualifying `--head`."""
    effective_repo = repo or _repo_from_pipeline_cmd(pipeline_cmd)
    resolved_origin = origin_owner
    if resolved_origin is None and not fork_owner and ":" not in str(branch or ""):
        resolved_origin = detect_origin_owner()
    head = format_pr_head(
        branch,
        repo=effective_repo,
        origin_owner=resolved_origin or "",
        fork_owner=fork_owner,
    )
    with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=True) as fh:
        fh.write(body)
        fh.flush()
        res = subprocess.run(
            pipeline_cmd + ["open-pr", "--head", head, "--title", title.strip(), "--body-file", fh.name],
            capture_output=True,
            text=True,
        )
    out = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    pr_num, pr_url = parse_opened_pr(out)
    return res.returncode == 0 and pr_num > 0, pr_num, pr_url, out


def remove_rework_label(repo: str, pr_num: int) -> None:
    """Remove `needs-rework` from an existing PR if present (best effort)."""
    subprocess.run(
        ["gh", "api", "-X", "DELETE", f"repos/{repo}/issues/{pr_num}/labels/needs-rework"],
        capture_output=True,
        text=True,
        check=False,
    )


def _as_bool(value, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("0", "false", "no", "off", "")


# ---------------------------------------------------------------------------
# Workflow Execution
# ---------------------------------------------------------------------------

max_parallel = int(args.get("max_parallel", 3) or 3)
team = str(args.get("team") or subprocess.check_output(["gh", "api", "user", "-q", ".login"], text=True)).strip().lower()
team_name = str(args.get("team_name", "Ginger") or "Ginger").strip()
explicit_issues = str(args.get("issues", "") or "").strip()
repo = str(args.get("repo", "sivaedupuganti/chilling-with-chai") or "sivaedupuganti/chilling-with-chai")
fork_owner = str(args.get("fork_owner", "") or "").strip()
origin_owner = detect_origin_owner()
fixer_model_arg = str(args.get("fixer_model", "auto") or "auto").strip()
skip_review_low_risk = _as_bool(args.get("skip_review_low_risk"), True)
max_tokens_per_fixer = int(args.get("max_tokens_per_fixer", 1_200_000) if args.get("max_tokens_per_fixer") is not None else 1_200_000)
max_seconds_per_fixer = int(args.get("max_seconds_per_fixer", 900) or 900)
pipeline_cmd = ["python3", "scripts/release_pipeline.py", "--repo", repo, "--team", team, "--team-name", team_name]

repo_owner = repo.split("/", 1)[0].strip().lower() if "/" in repo else ""
is_fork_repo = bool(fork_owner or (origin_owner and repo_owner and origin_owner.lower() != repo_owner))
base_branch_ref = resolve_base_ref()

phase("0. Check Queue")
# plan-fixes skips issues other people hold.
plan_args = ["--issues", explicit_issues] if explicit_issues else ["--max-parallel", "10"]
plan_out = subprocess.check_output(pipeline_cmd + ["plan-fixes", *plan_args, "--json"], text=True)
candidate_issues = json.loads(plan_out or "{}").get("issues") or []

log(
    f"Prioritized candidates={len(candidate_issues)} {[i['number'] for i in candidate_issues]} "
    f"(base={base_branch_ref}, fork={is_fork_repo}, originOwner={origin_owner or 'unknown'})"
)

if not candidate_issues:
    print(
        json.dumps(
            {
                "status": "idle",
                "message": "No issues are ready for this team.",
                "openedPrs": [],
                "tokensUsed": tokens_used(),
            },
            indent=2,
        )
    )
else:
    # Pre-fetch full issue descriptions & comments once in Python (0 LLM tokens).
    briefs_by_num = {
        int(c["number"]): fetch_issue_brief(repo, int(c["number"]), int(c.get("fixPr") or 0))
        for c in candidate_issues
    }
    for num, brief_text in briefs_by_num.items():
        if brief_fetch_failed(brief_text):
            log(f"Issue #{num}: pre-fetched brief is INCOMPLETE due to failed GitHub API request(s)")

    selected_issues = []
    fix_results = []
    opened_prs = []

    if len(candidate_issues) == 1 or (explicit_issues and len(candidate_issues) <= max_parallel):
        phase("1. Triage (Skipped — single/explicit selection)")
        for c in candidate_issues[:max_parallel]:
            num = int(c["number"])
            risk = infer_risk(c, briefs_by_num.get(num, ""))
            selected_issues.append({**c, "predictedFiles": [], "risk": risk, "conflictAvoidanceNote": ""})
        log(f"Skipped triager; selected {[(i['number'], i['risk']) for i in selected_issues]}")
    else:
        phase("1. Conflict-Aware Triage (issue-triager)")
        triage_schema = {
            "type": "object",
            "properties": {
                "selected": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "number": {"type": "integer"},
                            "title": {"type": "string"},
                            "branch": {"type": "string"},
                            "needsRework": {"type": "boolean"},
                            "predictedFiles": {"type": "array", "items": {"type": "string"}},
                            "risk": {"type": "string", "enum": ["low", "medium", "high"]},
                            "conflictAvoidanceNote": {"type": "string"},
                        },
                        "required": ["number", "title", "branch", "predictedFiles", "risk"],
                    },
                },
                "deferred": {"type": "array", "items": {"type": "integer"}},
                "rationale": {"type": "string"},
            },
            "required": ["selected", "rationale"],
        }

        candidate_briefs = [briefs_by_num[int(c["number"])] for c in candidate_issues]
        briefs_block = "\n\n---\n\n".join(candidate_briefs)
        brief_note = build_brief_prompt_note(candidate_briefs, role="triager")
        triager_prompt = (
            f"{load_agent_persona('issue-triager')}\n\n"
            f"You work for Team {team_name}. Candidate issues (your own claims and unclaimed owner-prioritized issues; "
            f"strictly choose ONLY from this list, up to {max_parallel}):\n"
            f"{json.dumps(candidate_issues, indent=2)}\n\n"
            f"{brief_note}\n\n"
            f"{briefs_block}\n\n"
            f"Predict touched files, classify risk for model routing (`low` = small CSS/theme/wording/question-bank data only, "
            f"`medium` = game logic/JS/endpoints, `high` = P0/auth/security/privacy/persistence), select up to {max_parallel} "
            f"highest-priority conflict-free issues, and return the selection via `finish`."
        )
        triage_res = await agent(
            prompt=triager_prompt,
            schema=triage_schema,
            role="Issue Triager",
            model="flash",
        )
        # Safety clamp: strictly intersect with owner-prioritized candidates and cap at max_parallel
        allowed_by_num = {int(c["number"]): c for c in candidate_issues}
        for item in triage_res.get("selected") or []:
            num = int(item.get("number") or 0)
            if num in allowed_by_num and len(selected_issues) < max_parallel:
                merged_item = {**allowed_by_num[num], **item}
                selected_issues.append(merged_item)
        log(f"Triager selected {[(i['number'], i.get('risk')) for i in selected_issues]}: {triage_res.get('rationale', '')}")

    # Claim before any work starts. Whoever loses a race for an issue simply leaves it.
    claimed_issues = []
    for item in selected_issues:
        num = str(item["number"])
        claim_cmd = ["claim", "--issues", num, "--branch", item.get("branch") or f"fix/issue-{num}"]
        if item.get("predictedFiles"):
            claim_cmd += ["--files", ", ".join(item["predictedFiles"])]
        claim = subprocess.run(pipeline_cmd + claim_cmd, text=True, capture_output=True)
        log(f"Claim #{num}: {(claim.stdout + claim.stderr).strip()}")
        if claim.returncode != 0:
            continue
        if item.get("paused"):
            subprocess.run(pipeline_cmd + ["resume", "--issues", num], check=True)
        claimed_issues.append(item)
    selected_issues = claimed_issues

    if selected_issues:
        phase("2. Parallel Issue Fix + Diff-Gated Peer Review")

        turn1_schema = {
            "type": "object",
            "properties": {
                "issueNumber": {"type": "integer"},
                "status": {"type": "string", "enum": ["ready_for_review", "blocked", "skipped"]},
                "branch": {"type": "string"},
                "pushed": {"type": "boolean"},
                "filesChanged": {"type": "array", "items": {"type": "string"}},
                "checksPassed": {"type": "boolean"},
                "prTitle": {"type": "string"},
                "prBody": {"type": "string"},
                "diffSummary": {"type": "string"},
                "summary": {"type": "string"},
            },
            "required": ["issueNumber", "status", "checksPassed", "pushed", "prTitle", "prBody", "summary"],
        }

        review_schema = {
            "type": "object",
            "properties": {
                "approved": {"type": "boolean"},
                "reviewedAllFiles": {"type": "boolean"},
                "inspectedOmittedFiles": {"type": "array", "items": {"type": "string"}},
                "mustFix": {"type": "array", "items": {"type": "string"}},
                "notes": {"type": "string"},
            },
            "required": ["approved", "reviewedAllFiles", "mustFix", "notes"],
        }

        turn2_schema = {
            "type": "object",
            "properties": {
                "issueNumber": {"type": "integer"},
                "status": {"type": "string", "enum": ["ready", "blocked", "skipped"]},
                "branch": {"type": "string"},
                "pushed": {"type": "boolean"},
                "filesChanged": {"type": "array", "items": {"type": "string"}},
                "testsPassed": {"type": "boolean"},
                "prTitle": {"type": "string"},
                "prBody": {"type": "string"},
                "summary": {"type": "string"},
            },
            "required": ["issueNumber", "status", "testsPassed", "pushed", "summary"],
        }

        fixer_persona = load_agent_persona("issue-fixer")
        reviewer_persona = load_agent_persona("pr-reviewer")

        async def fix_and_review_one(item):
            num = int(item["number"])
            branch = item.get("branch") or f"fix/issue-{num}"
            fix_pr = int(item.get("fixPr") or 0)
            issue_brief = briefs_by_num.get(num) or format_issue_brief(
                {"number": num, "title": item.get("title", ""), "body": ""},
                [],
                failed_fetches=[f"issue #{num}"],
            )
            risk = infer_risk(item, issue_brief)
            item = {**item, "risk": risk}
            chosen_model = select_fixer_model(item, fixer_model_arg)
            conflict_note = item.get("conflictAvoidanceNote") or ""
            brief_header = build_brief_prompt_note(issue_brief, role="fixer")
            rework_note = (
                "IMPORTANT: This issue has `needs-rework` because a prior attempt was sent back. "
                "Address EVERY comment.\n"
                if item.get("needsRework")
                else ""
            )
            if fix_pr:
                rework_note = (
                    f"IMPORTANT: PR #{fix_pr} for this issue is already open but cannot be merged yet. "
                    f"Check out its branch `{branch}`, merge `{base_branch_ref}` if it conflicts, fix the cause, "
                    f"and push to that same branch `{branch}`. Do NOT open a new PR.\n"
                )

            async def peer_review(diff_info, task, files, summary):
                """Review one pushed diff completely, in follow-up chunks when it is too long for one prompt."""
                unread_files = list(diff_info.get("partialFiles") or []) + list(diff_info.get("omittedFiles") or [])
                trunc_instruction = (
                    f"\nIMPORTANT: The diff below is TRUNCATED. Unread files: {unread_files}.\n"
                    f"You MUST inspect every unread file via `git diff {diff_info['baseRef']}...origin/{diff_info['branch']} -- <file>` "
                    f"before returning `approved: true`, set `reviewedAllFiles: true`, and list every inspected file in `inspectedOmittedFiles`. "
                    f"If you cannot read the remaining diff, return `approved: false` and `reviewedAllFiles: false`.\n"
                    if diff_info.get("truncated")
                    else "\nThe full diff is shown below (untruncated). Set `reviewedAllFiles: true` after reviewing it.\n"
                )
                review_brief_note = build_brief_prompt_note(issue_brief, role="reviewer")
                review_prompt = (
                    f"{reviewer_persona}\n\n"
                    f"{task} for Issue #{num}: {item['title']}\n"
                    f"Branch: {diff_info['branch']}\n"
                    f"Files changed: {files}\n"
                    f"Fixer summary: {summary}\n\n"
                    f"{review_brief_note}\n{issue_brief}\n"
                    f"{trunc_instruction}\n"
                    f"Diff (`{diff_info['baseRef']}...origin/{diff_info['branch']}`):\n{diff_info['text']}\n\n"
                    f"Check completeness, SSE privacy invariants, zero dependencies, dark/light CSS safety, "
                    f"and test coverage. Return verdict via `finish`."
                )
                raw_review = await agent(
                    prompt=review_prompt,
                    schema=review_schema,
                    role=f"Reviewer #{num}",
                    model="flash",
                )
                review = validate_review_verdict(raw_review, diff_info)

                # If review did not cover omitted files (whether reviewer approved blindly or refused), feed remaining chunks directly.
                if review.get("incompleteReview"):
                    chunks = list(diff_info.get("remainingChunks") or [])
                    if chunks and len(chunks) <= MAX_FOLLOWUP_REVIEW_CHUNKS:
                        chunk_results = []
                        for idx, chunk in enumerate(chunks, start=1):
                            chunk_prompt = (
                                f"{reviewer_persona}\n\n"
                                f"Follow-up audit chunk {idx}/{len(chunks)} for Issue #{num}: {item['title']}\n"
                                f"These files were omitted from the initial truncated diff: {chunk['files']}\n"
                                f"Audit every line below and return your verdict via `finish`.\n\n"
                                f"{chunk['text']}\n"
                            )
                            chunk_res = await agent(
                                prompt=chunk_prompt,
                                schema=review_schema,
                                role=f"Reviewer #{num} (chunk {idx}/{len(chunks)})",
                                model="flash",
                            )
                            chunk_results.append(chunk_res)
                        review = merge_followup_chunk_reviews(review, chunk_results)
                return review

            scope_tokens = {}

            async def run_one(scope):
                nonlocal scope_tokens
                fixer = agent(
                    prompt=fixer_persona,
                    role=f"Fixer #{num} ({chosen_model}/{risk})",
                    workspace="branch",
                    model=chosen_model,
                )
                try:
                    t1_prompt = (
                        f"Turn 1 — Implement, Verify Locally, Commit, and Push Branch (DO NOT open a PR; the workflow opens it).\n\n"
                        f"Issue #{num}: {item['title']}\n"
                        f"Repository: {repo}\n"
                        f"Risk (model routing): {risk} | Target branch: `{branch}` | Base ref: `{base_branch_ref}`\n"
                        f"Predicted files: {item.get('predictedFiles') or []}\n"
                        + (f"Conflict avoidance guidance: {conflict_note}\n" if conflict_note else "")
                        + rework_note
                        + f"\n{brief_header}\n\n"
                        + f"{issue_brief}\n\n"
                        + "Steps:\n"
                        + f"1. Fetch `{base_branch_ref}` and create `{branch}` cleanly off `{base_branch_ref}` "
                        + f"(use `{branch}-r2` if remote branch exists from a rejected PR; if it holds your team's own work or PR #{fix_pr or 'N/A'}, continue on it).\n"
                        + "2. Grep for target symbols/selectors first and read narrow line windows (avoid reading entire multi-thousand-line files).\n"
                        + "3. Implement the minimal clean fix + focused unit tests. If players can see the change, visually verify the running screen in BOTH light mode and dark mode.\n"
                        + "4. Iterate with targeted tests first, then run the full local checks once in one command: "
                        + "`STAGING_URL=\"\" python3 -m unittest discover -s tests -q && python3 scripts/validate_gameplay.py --in-process`.\n"
                        + f"5. Commit (`Fixes #{num}`) and push `git push -u origin <branch>` (do NOT call `open-pr`). "
                        + "Return `branch`, `pushed: true`, `filesChanged`, `prTitle`, `prBody` (1–2 plain-English sentences + `Fixes #"
                        + f"{num}`), and concise `diffSummary` via `finish`."
                    )
                    t1 = await fixer(t1_prompt, turn1_schema)
                    actual_branch = (t1.get("branch") or branch).strip()
                    if t1.get("status") != "ready_for_review" or not t1.get("checksPassed"):
                        scope_tokens = tokens_used(scope)
                        return {
                            "issueNumber": num,
                            "status": t1.get("status", "blocked"),
                            "model": chosen_model,
                            "risk": risk,
                            "prNumber": fix_pr,
                            "prUrl": "",
                            "branch": actual_branch,
                            "filesChanged": t1.get("filesChanged") or [],
                            "testsPassed": False,
                            "summary": t1.get("summary", "Blocked in Turn 1"),
                        }

                    # Inspect the REAL git diff before deciding whether internal peer review can be skipped.
                    diff_info = fetch_branch_diff(
                        actual_branch,
                        fallback=t1.get("diffSummary", ""),
                        base_ref=base_branch_ref,
                    )
                    pushed = bool(t1.get("pushed"))
                    # A branch that was not pushed has nothing to review yet: Turn 2 pushes it, and the review follows.
                    run_review = pushed and should_run_peer_review(
                        item,
                        diff_info=diff_info,
                        skip_review_low_risk=skip_review_low_risk,
                    )
                    log(
                        f"Issue #{num}: real diff ok={diff_info.get('ok')} files={diff_info.get('files')} "
                        f"lines={diff_info.get('linesChanged')} truncated={diff_info.get('truncated')} "
                        f"-> run_review={run_review}"
                    )

                    if run_review:
                        review = await peer_review(
                            diff_info,
                            "Audit Turn 1 fix",
                            diff_info.get("files") or t1.get("filesChanged") or [],
                            t1.get("summary", ""),
                        )

                        # Never proceed to open a PR when review could not verify a truncated diff.
                        if review.get("incompleteReview"):
                            scope_tokens = tokens_used(scope)
                            return {
                                "issueNumber": num,
                                "status": "blocked",
                                "model": chosen_model,
                                "risk": risk,
                                "prNumber": fix_pr,
                                "prUrl": "",
                                "branch": actual_branch,
                                "filesChanged": diff_info.get("files") or t1.get("filesChanged") or [],
                                "testsPassed": True,
                                "summary": f"Peer review could not verify full truncated diff: {review.get('notes', '')}",
                            }
                    else:
                        review = {
                            "approved": True,
                            "reviewedAllFiles": True,
                            "mustFix": [],
                            "notes": (
                                "Skipped internal review after verifying small style/doc/bank-only diff"
                                if pushed
                                else "Not reviewed yet: the branch was not pushed in Turn 1"
                            ),
                        }

                    pr_title = (t1.get("prTitle") or item["title"]).strip()
                    pr_body = ensure_pr_body(num, t1.get("prBody", ""), t1.get("summary", ""))
                    files_changed = diff_info.get("files") or t1.get("filesChanged") or []
                    summary = t1.get("summary", "")

                    # Only wake up Turn 2 if peer review requested changes or Turn 1 failed to push.
                    if not review.get("approved") or not pushed:
                        must_fix_lines = "\n".join(f"- {m}" for m in (review.get("mustFix") or []))
                        reason_block = (
                            f"Peer review requested fixes:\n{must_fix_lines}\nNotes: {review.get('notes', '')}"
                            if not review.get("approved")
                            else "Branch was not pushed in Turn 1. Push the committed branch now."
                        )
                        t2_prompt = (
                            f"Turn 2 — {reason_block}\n\n"
                            f"Apply every requested fix, re-run the full local checks once "
                            f"(`STAGING_URL=\"\" python3 -m unittest discover -s tests -q && python3 scripts/validate_gameplay.py --in-process`), "
                            f"commit, and push `git push -u origin {git_branch_name(actual_branch)}` (do NOT call `open-pr`). "
                            f"Return updated `branch`, `pushed`, `filesChanged`, `testsPassed`, `prTitle`, `prBody`, and `summary` via `finish`."
                        )
                        t2 = await fixer(rework_note + t2_prompt, turn2_schema)
                        actual_branch = (t2.get("branch") or actual_branch).strip()
                        pushed = bool(t2.get("pushed"))
                        files_changed = t2.get("filesChanged") or files_changed
                        pr_title = (t2.get("prTitle") or pr_title).strip()
                        pr_body = ensure_pr_body(num, t2.get("prBody", ""), t2.get("summary", "") or summary)
                        summary = t2.get("summary", "") or summary
                        if t2.get("status") != "ready" or not t2.get("testsPassed") or not pushed:
                            scope_tokens = tokens_used(scope)
                            return {
                                "issueNumber": num,
                                "status": t2.get("status", "blocked"),
                                "model": chosen_model,
                                "risk": risk,
                                "prNumber": fix_pr,
                                "prUrl": "",
                                "branch": actual_branch,
                                "filesChanged": files_changed,
                                "testsPassed": bool(t2.get("testsPassed")),
                                "summary": summary or "Blocked in Turn 2",
                            }

                        # The fixer's own report is not a review: read what was really pushed before publishing it.
                        fixes_requested = not review.get("approved")
                        rejected_sha = diff_info.get("headSha", "") if fixes_requested else ""
                        diff_info = fetch_branch_diff(actual_branch, fallback=summary, base_ref=base_branch_ref)
                        files_changed = diff_info.get("files") or files_changed
                        problem = final_commit_problem(diff_info, rejected_sha)
                        if not problem and (
                            fixes_requested
                            or should_run_peer_review(item, diff_info=diff_info, skip_review_low_risk=skip_review_low_risk)
                        ):
                            task = "Audit the final pushed commit"
                            if fixes_requested:
                                task += f" (confirm that each requested fix is done:\n{must_fix_lines}\n{review.get('notes', '')}\n)"
                            review = await peer_review(diff_info, task, files_changed, summary)
                            if not review.get("approved"):
                                findings = "; ".join(str(m) for m in (review.get("mustFix") or [])) or review.get("notes", "")
                                problem = f"The final pushed commit did not pass peer review: {findings}"
                        log(f"Issue #{num}: final commit {diff_info.get('headSha') or 'unknown'} -> {problem or 'ok'}")
                        if problem:
                            scope_tokens = tokens_used(scope)
                            return {
                                "issueNumber": num,
                                "status": "blocked",
                                "model": chosen_model,
                                "risk": risk,
                                "prNumber": fix_pr,
                                "prUrl": "",
                                "branch": actual_branch,
                                "filesChanged": files_changed,
                                "testsPassed": True,
                                "summary": problem,
                            }

                    # Open PR (or clear rework label on existing PR) directly in Python — 0 LLM tokens.
                    if fix_pr:
                        remove_rework_label(repo, fix_pr)
                        scope_tokens = tokens_used(scope)
                        return {
                            "issueNumber": num,
                            "status": "pr_opened",
                            "model": chosen_model,
                            "risk": risk,
                            "prNumber": fix_pr,
                            "prUrl": f"https://github.com/{repo}/pull/{fix_pr}",
                            "branch": actual_branch,
                            "filesChanged": files_changed,
                            "testsPassed": True,
                            "summary": summary,
                        }

                    ok, pr_num, pr_url, open_out = open_pr_via_pipeline(
                        pipeline_cmd,
                        actual_branch,
                        pr_title,
                        pr_body,
                        repo=repo,
                        fork_owner=fork_owner,
                        origin_owner=origin_owner,
                    )
                    scope_tokens = tokens_used(scope)
                    return {
                        "issueNumber": num,
                        "status": "pr_opened" if ok else "blocked",
                        "model": chosen_model,
                        "risk": risk,
                        "prNumber": pr_num,
                        "prUrl": pr_url,
                        "branch": actual_branch,
                        "filesChanged": files_changed,
                        "testsPassed": True,
                        "summary": summary if ok else f"Branch pushed, but open-pr failed: {open_out}",
                    }
                finally:
                    del fixer

            # One fixer, and up to two complete reviews: of Turn 1, and of the final commit after Turn 2.
            budget_kwargs = {"max_agents": 1 + 2 * (1 + MAX_FOLLOWUP_REVIEW_CHUNKS), "max_seconds": max_seconds_per_fixer}
            if max_tokens_per_fixer > 0:
                budget_kwargs["max_tokens"] = max_tokens_per_fixer

            try:
                res = await with_budget(run_one, **budget_kwargs)
                res["tokens"] = scope_tokens
                return res
            except BudgetExceeded as exc:
                log(f"Issue #{num}: stopped by per-fixer budget ({exc})")
                return {
                    "issueNumber": num,
                    "status": "budget_exceeded",
                    "model": chosen_model,
                    "risk": risk,
                    "prNumber": fix_pr,
                    "prUrl": "",
                    "branch": branch,
                    "filesChanged": [],
                    "testsPassed": False,
                    "summary": f"Stopped by per-fixer budget: {exc}",
                    "tokens": scope_tokens,
                }
            except Exception as exc:
                log(f"Issue #{num}: fixer error ({exc})")
                return {
                    "issueNumber": num,
                    "status": "blocked",
                    "model": chosen_model,
                    "risk": risk,
                    "prNumber": fix_pr,
                    "prUrl": "",
                    "branch": branch,
                    "filesChanged": [],
                    "testsPassed": False,
                    "summary": f"Fixer failed: {exc}",
                    "tokens": scope_tokens,
                }

        fix_results = await parallel(selected_issues, fix_and_review_one)
        for res in fix_results:
            tok = res.get("tokens") or {}
            log(
                f"Issue #{res['issueNumber']} [{res.get('model', '?')}/{res.get('risk', '?')}]: "
                f"{res['status']} (PR #{res.get('prNumber', 0)}) "
                f"tokens={tok.get('total_tokens', 0)} (in={tok.get('input_tokens', 0)}, "
                f"out={tok.get('output_tokens', 0)}, cache={tok.get('cache_read_tokens', 0)}) — {res['summary']}"
            )
            if res.get("status") == "pr_opened" and res.get("prNumber"):
                opened_prs.append(int(res["prNumber"]))

    total_tokens = tokens_used()
    log(
        f"Workflow total tokens={total_tokens.get('total_tokens', 0)} "
        f"(in={total_tokens.get('input_tokens', 0)}, out={total_tokens.get('output_tokens', 0)}, "
        f"cache={total_tokens.get('cache_read_tokens', 0)})"
    )
    print(
        json.dumps(
            {
                "status": "prs_opened" if opened_prs else "no_prs_opened",
                "selectedIssues": [i["number"] for i in selected_issues],
                "fixResults": fix_results,
                "openedPrs": opened_prs,
                "tokensUsed": total_tokens,
            },
            indent=2,
        )
    )
