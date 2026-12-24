"""Curated multi-answer niche trivia bank for Starshot (simultaneous space-launch multiplayer).

Each prompt has many valid answers stratified into 6 space-launch altitude tiers
(the rarer the valid answer, the farther your rocket flies from Earth!):
  - liftoff        (10 pts  / 100 km): Most obvious, first-thought answers
  - stratosphere   (15 pts  / 150 km): The "I'm being clever" trap everyone guesses
  - low_orbit      (30 pts  / 300 km): Solid, well-known mid-tier answers
  - lunar          (60 pts  / 600 km): Uncommon, thoughtful answers
  - interplanetary (85 pts  / 850 km): Specialized, niche knowledge
  - supernova      (100 pts / 1000 km): Ultra-obscure deep-space gems

Answer entries can be either a canonical string (e.g. "Flamingo") or a tuple
of (canonical_display_name, [list_of_aliases]) so shorthand/alternate names
match seamlessly.
"""

import re
import unicodedata
from typing import Dict, List, Tuple, Union

AnswerSpec = Union[str, Tuple[str, List[str]]]

STARSHOT_TIERS: Dict[str, Dict] = {
    "supernova": {
        "id": "supernova",
        "label": "Supernova!",
        "shortLabel": "Supernova",
        "points": 100,
        "altitude": 1000,
        "zone": "Deep Space",
        "order": 6,
    },
    "interplanetary": {
        "id": "interplanetary",
        "label": "Interplanetary",
        "shortLabel": "Interplanetary",
        "points": 85,
        "altitude": 850,
        "zone": "Outer Planets",
        "order": 5,
    },
    "lunar": {
        "id": "lunar",
        "label": "Lunar Orbit",
        "shortLabel": "Lunar",
        "points": 60,
        "altitude": 600,
        "zone": "Lunar Space",
        "order": 4,
    },
    "low_orbit": {
        "id": "low_orbit",
        "label": "Low Orbit",
        "shortLabel": "Low Orbit",
        "points": 30,
        "altitude": 300,
        "zone": "Low Earth Orbit",
        "order": 3,
    },
    "stratosphere": {
        "id": "stratosphere",
        "label": "Stratosphere Trap",
        "shortLabel": "Stratosphere",
        "points": 15,
        "altitude": 150,
        "zone": "Stratosphere",
        "order": 2,
    },
    "liftoff": {
        "id": "liftoff",
        "label": "Liftoff",
        "shortLabel": "Liftoff",
        "points": 10,
        "altitude": 100,
        "zone": "Troposphere",
        "order": 1,
    },
    "scrubbed": {
        "id": "scrubbed",
        "label": "Launch Scrubbed",
        "shortLabel": "Scrubbed",
        "points": 0,
        "altitude": 0,
        "zone": "Launchpad",
        "order": 0,
    },
}

TIER_ORDER = ("liftoff", "stratosphere", "low_orbit", "lunar", "interplanetary", "supernova")


def _expand_answers(tiers: Dict[str, List[AnswerSpec]]) -> Dict[str, List[Dict]]:
    """Normalize shorthand answer specs into JSON-serializable {name, aliases} dicts."""
    out: Dict[str, List[Dict]] = {}
    for tier_id in TIER_ORDER:
        entries = []
        for item in tiers.get(tier_id, []):
            if isinstance(item, tuple):
                name, aliases = item
                entries.append({"name": name, "aliases": list(aliases)})
            else:
                entries.append({"name": str(item), "aliases": []})
        out[tier_id] = entries
    return out


def _q(qid: str, category: str, text: str, hint: str, tiers: Dict[str, List[AnswerSpec]]) -> Dict:
    return {
        "id": qid,
        "category": category,
        "text": text,
        "hint": hint,
        "tiers": _expand_answers(tiers),
    }


from server.security import check_kids_friendly as _check_kids_friendly
from server.starshot_bank_core import build_core_questions as _build_core_questions
from server.starshot_bank_pack1 import build_pack1_questions as _build_pack1_questions
from server.starshot_bank_pack2 import build_pack2_questions as _build_pack2_questions
from server.starshot_bank_pack3 import build_pack3_questions as _build_pack3_questions
from server.starshot_bank_pack4 import build_pack4_questions as _build_pack4_questions


def _clean_question_tiers(q: Dict) -> Dict:
    """Guarantee zero cross-tier duplicates and 100% kid-safe answers across the bank."""
    seen = set()
    cleaned_tiers: Dict[str, List[Dict]] = {}
    for tid in TIER_ORDER:
        kept = []
        for entry in q.get("tiers", {}).get(tid, []):
            name = str(entry.get("name") or "").strip()
            key = name.lower()
            if not name or key in seen:
                continue
            if not _check_kids_friendly(name)[0]:
                continue
            aliases = [
                str(a).strip()
                for a in (entry.get("aliases") or [])
                if str(a).strip() and _check_kids_friendly(str(a))[0]
            ]
            seen.add(key)
            kept.append({"name": name, "aliases": aliases})
        cleaned_tiers[tid] = kept
    return {**q, "tiers": cleaned_tiers}


STARSHOT_QUESTIONS: List[Dict] = []
STARSHOT_QUESTIONS.extend(_build_core_questions(_q))
STARSHOT_QUESTIONS.extend(_build_pack1_questions(_q))
STARSHOT_QUESTIONS.extend(_build_pack2_questions(_q))
STARSHOT_QUESTIONS.extend(_build_pack3_questions(_q))
STARSHOT_QUESTIONS.extend(_build_pack4_questions(_q))
STARSHOT_QUESTIONS[:] = [_clean_question_tiers(q) for q in STARSHOT_QUESTIONS]


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_starshot_text(text: str) -> str:
    clean = _strip_accents(text).lower().strip()
    clean = re.sub(r"[\'\"`’‘.,!?;:()\-_/\\]+", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def _strip_leading_article(text: str) -> str:
    for art in ("the ", "an ", "a "):
        if text.startswith(art) and len(text) > len(art) + 1:
            return text[len(art) :].strip()
    return text


def _singular_variants(text: str) -> List[str]:
    out = [text]
    stripped = _strip_leading_article(text)
    if stripped != text:
        out.append(stripped)
    extra = []
    for v in out:
        if len(v) > 4 and v.endswith("ies"):
            extra.append(v[:-3] + "y")
        if len(v) > 4 and v.endswith("ves"):
            extra.append(v[:-3] + "f")
            extra.append(v[:-3] + "fe")
        if len(v) > 4 and v.endswith("es"):
            extra.append(v[:-2])
        if len(v) > 3 and v.endswith("s") and not v.endswith("ss") and not v.endswith("us"):
            extra.append(v[:-1])
        if len(v) > 2 and not v.endswith("s"):
            extra.append(v + "s")
    seen = set()
    uniq = []
    for item in out + extra:
        if item and item not in seen:
            seen.add(item)
            uniq.append(item)
    return uniq


def _phonetic_key(text: str) -> str:
    """Lightweight phonetic key to catch tricky English misspellings (e.g., krysanthemum -> chrysanthemum)."""
    s = re.sub(r"[^a-z]", "", normalize_starshot_text(text))
    if not s:
        return ""
    replacements = (
        ("ph", "f"),
        ("ch", "k"),
        ("ck", "k"),
        ("qu", "kw"),
        ("gh", "g"),
        ("kn", "n"),
        ("wr", "r"),
        ("ps", "s"),
        ("pt", "t"),
        ("ae", "e"),
        ("oe", "e"),
        ("ee", "i"),
        ("ea", "i"),
        ("oo", "u"),
        ("ou", "u"),
        ("c", "k"),
        ("z", "s"),
        ("y", "i"),
        ("w", "v"),
    )
    for old, new in replacements:
        s = s.replace(old, new)
    collapsed = [s[0]]
    for ch in s[1:]:
        if ch != collapsed[-1]:
            collapsed.append(ch)
    s = "".join(collapsed)
    if len(s) <= 2:
        return s
    head = s[0]
    body = re.sub(r"[aeiou]", "", s[1:])
    return head + body


def _damerau_levenshtein(a: str, b: str) -> int:
    """Optimal string alignment / Damerau-Levenshtein distance (treats adjacent transpositions as cost 1)."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev2 = None
    prev1 = list(range(lb + 1))
    for i in range(1, la + 1):
        curr = [i] + [0] * lb
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cost = 0 if ca == b[j - 1] else 1
            val = min(
                prev1[j] + 1,
                curr[j - 1] + 1,
                prev1[j - 1] + cost,
            )
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == b[j - 1]:
                val = min(val, prev2[j - 2] + 1)
            curr[j] = val
        prev2 = prev1
        prev1 = curr
    return prev1[lb]


def _iter_prompt_candidates(prompt: Dict) -> List[Tuple[str, str, str]]:
    """Yield (tier_id, canonical_name, candidate_variant_text) for every answer & alias."""
    tiers = (prompt or {}).get("tiers") or {}
    candidates: List[Tuple[str, str, str]] = []
    for tier_id in TIER_ORDER:
        for entry in tiers.get(tier_id) or []:
            if isinstance(entry, dict):
                name = str(entry.get("name") or "").strip()
                aliases = [str(a).strip() for a in (entry.get("aliases") or []) if str(a).strip()]
            else:
                name = str(entry or "").strip()
                aliases = []
            if not name:
                continue
            candidates.append((tier_id, name, name))
            for alias in aliases:
                candidates.append((tier_id, name, alias))
    return candidates


def match_starshot_answer(prompt: Dict, raw_answer: str) -> Dict:
    """Evaluate a player's answer against a Starshot prompt, auto-correcting spelling to the most relevant valid answer.

    Returns a dict with:
      matched, canonical, rawAnswer, spellCorrected, tier, tierLabel, points, altitude, zone
    """
    raw = str(raw_answer or "").strip()
    norm = normalize_starshot_text(raw)
    scrubbed_tier = STARSHOT_TIERS["scrubbed"]
    if not norm or not prompt:
        return {
            "matched": False,
            "canonical": "",
            "rawAnswer": raw,
            "spellCorrected": False,
            "tier": "scrubbed",
            "tierLabel": scrubbed_tier["label"],
            "points": 0,
            "altitude": 0,
            "zone": scrubbed_tier["zone"],
        }

    input_variants = _singular_variants(norm)
    input_variant_set = set(input_variants)
    input_compact = norm.replace(" ", "")
    candidates = _iter_prompt_candidates(prompt)

    # Pass 1: Exact normalized match (or compact no-space match like "t rex" vs "trex")
    for tier_id, canonical, cand_text in candidates:
        cand_norm = normalize_starshot_text(cand_text)
        if cand_norm == norm or cand_norm.replace(" ", "") == input_compact:
            t = STARSHOT_TIERS[tier_id]
            return {
                "matched": True,
                "canonical": canonical,
                "rawAnswer": raw,
                "spellCorrected": False,
                "tier": tier_id,
                "tierLabel": t["label"],
                "points": t["points"],
                "altitude": t["altitude"],
                "zone": t["zone"],
            }

    # Pass 2: Singular/plural or leading-article match (not flagged as a typo)
    for tier_id, canonical, cand_text in candidates:
        cand_norm = normalize_starshot_text(cand_text)
        cand_variants = set(_singular_variants(cand_norm))
        if input_variant_set & cand_variants:
            t = STARSHOT_TIERS[tier_id]
            return {
                "matched": True,
                "canonical": canonical,
                "rawAnswer": raw,
                "spellCorrected": False,
                "tier": tier_id,
                "tierLabel": t["label"],
                "points": t["points"],
                "altitude": t["altitude"],
                "zone": t["zone"],
            }

    # Pass 3: Spelling correction based on most relevant answer (Damerau-Levenshtein + phonetic skeleton)
    base_input = _strip_leading_article(norm)
    if len(base_input.replace(" ", "")) < 4:
        return {
            "matched": False,
            "canonical": "",
            "rawAnswer": raw,
            "spellCorrected": False,
            "tier": "scrubbed",
            "tierLabel": scrubbed_tier["label"],
            "points": 0,
            "altitude": 0,
            "zone": scrubbed_tier["zone"],
        }

    in_phon = _phonetic_key(base_input)
    in_compact = base_input.replace(" ", "")
    best = None

    tier_familiarity = {
        "liftoff": 0.015,
        "stratosphere": 0.013,
        "low_orbit": 0.011,
        "lunar": 0.009,
        "interplanetary": 0.007,
        "supernova": 0.005,
    }

    for tier_id, canonical, cand_text in candidates:
        cand_norm = _strip_leading_article(normalize_starshot_text(cand_text))
        cand_compact = cand_norm.replace(" ", "")
        if not cand_compact:
            continue

        best_dist = _damerau_levenshtein(in_compact, cand_compact)
        for iv in input_variants:
            iv_c = iv.replace(" ", "")
            if len(iv_c) >= 4:
                d = _damerau_levenshtein(iv_c, cand_compact)
                if d < best_dist:
                    best_dist = d

        max_len = max(len(in_compact), len(cand_compact))
        if max_len == 0:
            continue
        char_sim = 1.0 - (best_dist / max_len)

        cand_phon = _phonetic_key(cand_norm)
        phon_dist = _damerau_levenshtein(in_phon, cand_phon) if (in_phon and cand_phon) else 99
        phon_max = max(len(in_phon), len(cand_phon), 1)
        phon_sim = 1.0 - (phon_dist / phon_max)
        exact_phon = bool(in_phon and cand_phon and in_phon == cand_phon and len(in_phon) >= 3)

        accepted = False
        if max_len <= 5:
            accepted = (best_dist <= 1 and char_sim >= 0.75) or (exact_phon and best_dist <= 2 and char_sim >= 0.6)
        elif max_len <= 8:
            accepted = (
                (best_dist <= 2 and char_sim >= 0.71)
                or (exact_phon and best_dist <= 2 and char_sim >= 0.62)
                or (phon_dist <= 1 and best_dist <= 2 and char_sim >= 0.66)
            )
        else:
            max_allowed_dist = min(4, max(2, int(max_len * 0.30)))
            accepted = (
                (best_dist <= max_allowed_dist and char_sim >= 0.70)
                or (exact_phon and best_dist <= max_allowed_dist + 1 and char_sim >= 0.62)
                or (phon_sim >= 0.80 and best_dist <= max_allowed_dist and char_sim >= 0.65)
            )

        if not accepted:
            continue

        same_start = 0.03 if (in_compact[0] == cand_compact[0] or (in_phon and cand_phon and in_phon[0] == cand_phon[0])) else 0.0
        phon_bonus = 0.14 if exact_phon else (0.08 * phon_sim)
        score = (char_sim * 0.82) + phon_bonus + same_start + tier_familiarity.get(tier_id, 0.0)
        if best is None or score > best[0]:
            best = (score, tier_id, canonical)

    if best is not None:
        _, tier_id, canonical = best
        t = STARSHOT_TIERS[tier_id]
        return {
            "matched": True,
            "canonical": canonical,
            "rawAnswer": raw,
            "spellCorrected": True,
            "tier": tier_id,
            "tierLabel": t["label"],
            "points": t["points"],
            "altitude": t["altitude"],
            "zone": t["zone"],
        }

    return {
        "matched": False,
        "canonical": "",
        "rawAnswer": raw,
        "spellCorrected": False,
        "tier": "scrubbed",
        "tierLabel": scrubbed_tier["label"],
        "points": 0,
        "altitude": 0,
        "zone": scrubbed_tier["zone"],
    }
