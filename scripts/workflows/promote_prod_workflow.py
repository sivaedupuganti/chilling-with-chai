"""Multi-agent Antigravity workflow: Validated Per-PR Blue/Green Production Promotion.

Run via `run_workflow(ScriptPath="/Users/sivaedupuganti/agyexplore/GreatMinds/scripts/workflows/promote_prod_workflow.py", Args={...})`.

Manual Step 2 Respected:
  - Exits immediately with 0 agents spawned if no individual PRs are owner-approved in
    Production /admin#releases (`promotionPending != true` or `promotionPrNumbers` empty).
  - Promotes ONLY the owner-approved PR subset via `prod-release-captain` (Gates 2, 3, and 4)
    and refreshes Staging with any remaining healthy unmerged PRs.
"""

import json
import urllib.request
from pathlib import Path

repo = str(args.get("repo", "sivaedupuganti/chilling-with-chai") or "sivaedupuganti/chilling-with-chai")
wait_for_idle = bool(args.get("wait", True))


def load_agent_persona(name: str) -> str:
    p = Path(".agents/agents") / f"{name}.md"
    text = p.read_text(encoding="utf-8")
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


phase("0. Check Owner Per-PR Approval Queue")
req = urllib.request.Request(
    "https://chillinwithchai.fun/api/health",
    headers={"Accept": "application/json", "User-Agent": "ChillingWithChai-ProdPromoter/1.0"},
)
with urllib.request.urlopen(req, timeout=10.0) as resp:
    prod_health = json.loads(resp.read().decode("utf-8"))

pending = bool(prod_health.get("promotionPending"))
approved_prs = prod_health.get("promotionPrNumbers") or []
log(f"Production rev={prod_health.get('revision')}, promotionPending={pending}, approvedPrs={approved_prs}")

if not pending or not approved_prs:
    print(
        json.dumps(
            {
                "status": "idle",
                "message": "No owner-approved PRs queued at https://chillinwithchai.fun/admin#releases.",
                "promotedPrs": [],
            },
            indent=2,
        )
    )
else:
    phase("1. Gated Blue/Green Rollout (prod-release-captain)")
    captain_schema = {
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": ["promoted", "blocked", "rolled_back"]},
            "promotedPrs": {"type": "array", "items": {"type": "integer"}},
            "productionRevision": {"type": "string"},
            "healthy": {"type": "boolean"},
            "stagingRefreshed": {"type": "boolean"},
            "summary": {"type": "string"},
        },
        "required": ["status", "promotedPrs", "healthy", "summary"],
    }
    wait_flag = " --wait" if wait_for_idle else ""
    captain_prompt = (
        f"{load_agent_persona('prod-release-captain')}\n\n"
        f"Repository: {repo}\n"
        f"Owner-approved PR subset to promote: {approved_prs}\n"
        f"Current live Production revision (Blue): {prod_health.get('revision')}\n\n"
        f"Execute `python3 scripts/release_pipeline.py --repo {repo} promote{wait_flag}` "
        f"(with `BypassSandbox: true`). Verify Gate 2 receipt, Gate 3 Green 8-game validation, "
        f"Gate 4 post-cutover health, and Staging refresh for remaining healthy PRs. "
        f"Return structured JSON via `finish`."
    )
    res = await agent(
        prompt=captain_prompt,
        schema=captain_schema,
        role="Prod Release Captain",
    )
    log(f"Prod Release Captain: {res.get('status')} — {res.get('summary')}")
    print(json.dumps(res, indent=2))
