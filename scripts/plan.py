#!/usr/bin/env python3
"""Cycle planner. `candidates` gathers every possible action (audit findings, own-data opportunities, teardown backlog)
with the numbers behind it and does not rank: the model picks, judging this site and niche (references/principles.md).
Teardown work needs a teardown younger than 35 days; at most `caps.proposals_per_cycle` minus open proposals."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import serp_teardown  # type: ignore  # noqa: E402
from twwa_lib import cli, state as st  # noqa: E402

GROUP = {"tracking_fix": 1, "gbp_identity_edit": 2, "gbp_content_edit": 2, "gbp_post": 2, "tech_fix": 3, "robots_policy": 3,
         "onpage_rewrite": 3, "cro_change": 3, "review_engine": 4, "review_reply": 4, "citation": 5, "new_page": 6,
         "page_refresh": 6, "page_consolidate": 6, "offsite_mention": 7, "ai_refinement": 8}
METRIC = {"tracking_fix": "leads.count", "gbp_identity_edit": "gbp.impressions_maps", "gbp_content_edit": "gbp.calls",
          "tech_fix": "gsc.impressions", "onpage_rewrite": "gsc.clicks", "page_refresh": "gsc.clicks", "new_page": "gsc.impressions",
          "review_engine": "gbp.reviews_last_90", "citation": "grid.solv", "offsite_mention": "ai.mention_rate",
          "ai_refinement": "ai.mention_rate", "page_consolidate": "gsc.clicks", "cro_change": "leads.count"}


def _latest_findings(state: Path) -> List[Dict[str, Any]]:
    out = []
    for src in ("site", "check"):
        s = st.load_latest_snapshot(state, src)
        if s:
            out += s.get("findings", [])
    return out


def teardown_age(state: Path) -> int:
    base = state / "teardowns"
    ds = sorted(p.name for p in base.glob("????-??-??")) if base.is_dir() else []
    if not ds:
        return 10 ** 6
    return (st.today_date() - st.parse_date(ds[-1])).days


def open_proposals(state: Path) -> int:
    import twwa_actions  # type: ignore
    acts = twwa_actions.fold(st.read_jsonl(state / "actions.jsonl"))
    return sum(1 for a in acts.values() if a.get("state") in ("proposed", "approved"))


def _gsc_numbers(state: Path) -> Tuple[Optional[float], Dict[str, int]]:
    """Clicks per 28 days (None without a snapshot) and impressions per query."""
    snap = st.load_latest_snapshot(state, "gsc")
    if not snap:
        return None, {}
    rows = snap.get("rows") or []
    impressions: Dict[str, int] = {}
    for r in rows:
        if r.get("query"):
            q = r["query"].lower()
            impressions[q] = impressions.get(q, 0) + (r.get("impressions") or 0)
    # page totals include the clicks of queries Google hides, so prefer them over query rows
    clicks = sum(r.get("clicks") or 0 for r in (snap.get("pages") or rows))
    rng = snap.get("range") or {}
    days = (st.parse_date(rng["end"]) - st.parse_date(rng["start"])).days + 1 if rng.get("start") and rng.get("end") else 28
    return clicks * 28.0 / max(days, 1), impressions


def _candidate(cid: str, ref: str, source: str, action_type: str, title_de: str, **extra: Any) -> Dict[str, Any]:
    c = {"id": cid, "ref": ref, "source": source, "action_type": action_type, "title_de": title_de, "queries": [], "pages": [],
         "priority_group": GROUP.get(action_type, 6), "p1": False, "scope_proposal": False, "window_days": None, "facts": {}}
    c.update(extra)
    return c


def candidates(state: Path) -> Dict[str, Any]:
    cfg = st.load_config(state)
    caps = cfg.get("caps") or {}
    clicks, impressions = _gsc_numbers(state)
    little = clicks is None or clicks < cfg["thresholds"]["planning"]["little_data_clicks_28d"]
    found: Dict[str, Dict[str, Any]] = {}
    notes: List[str] = []

    def add(c: Dict[str, Any]) -> None:
        cid, n = c["id"], 2
        while c["id"] in found:
            if found[c["id"]]["title_de"] == c["title_de"] and found[c["id"]]["facts"] == c["facts"]:
                return  # the same item from two snapshots
            c["id"], n = "%s#%d" % (cid, n), n + 1
        found[c["id"]] = c

    for f in _latest_findings(state):
        if f.get("status") != "verified":
            continue
        url = (f.get("evidence") or {}).get("url")
        at = f.get("action_type") or "tech_fix"
        facts = {"severity": f.get("severity")}
        if f.get("detail_de"):
            facts["detail_de"] = f["detail_de"]
        add(_candidate("finding:%s:%s" % (f["id"], url or "-"), f["id"], "finding", at, f.get("title_de") or f["id"],
                       pages=[url] if url else [], priority_group=f.get("priority_group") or GROUP.get(at, 3),
                       p1=f.get("severity") == "P1", facts=facts))

    for o in (st.load_latest_snapshot(state, "opportunities") or {}).get("items", []):
        if not o.get("action_type"):
            notes.append(o["reason_de"])
            continue
        key = o.get("query") or o.get("page") or o.get("cluster") or o.get("fact") or "-"
        pages = [o["page"]] if o.get("page") else [p["page"] for p in o.get("pages") or []]
        add(_candidate("opp:%s:%s" % (o["kind"], key), o["kind"], "opportunity", o["action_type"], o["reason_de"],
                       queries=[o["query"]] if o.get("query") else list(o.get("queries") or []), pages=pages,
                       priority_group=o.get("priority_group") or GROUP.get(o["action_type"], 6),
                       facts={k: o[k] for k in ("impressions", "clicks", "position", "ctr", "expected", "value") if o.get(k) is not None}))

    if teardown_age(state) > cfg["thresholds"]["teardown"]["valid_days"]:
        notes.append("Teardown fehlt oder ist älter als %d Tage: keine Wettbewerbs-Aktionen in der Liste. Erst `serp_teardown.py run`."
                     % cfg["thresholds"]["teardown"]["valid_days"])
    else:
        for i in (st.load_json(state / "backlog.json", {}) or {}).get("items", []):
            if i.get("source") != "teardown" or i.get("status", "open") != "open":
                continue
            facts = {k: i[k] for k in ("winnability", "gap_share", "first_signal_de", "note_de") if i.get(k) is not None}
            facts["effort"] = serp_teardown.EFFORT.get(i["action_type"], "M")
            seen = [impressions[q.lower()] for q in i.get("queries") or [] if q.lower() in impressions]
            if seen:
                facts["impressions"] = sum(seen)
            add(_candidate("teardown:%s" % i["key"], i["key"], "teardown", i["action_type"], i["reason_de"],
                           queries=list(i.get("queries") or []), scope_proposal=bool(i.get("scope_proposal")),
                           window_days=i.get("evaluate_after_days"), facts=facts))

    return {"date": st.today(), "slots": max(0, caps.get("proposals_per_cycle", 5) - open_proposals(state)),
            "mode": "little_data" if little else "data", "candidates": list(found.values()),
            "long_queries": (st.load_latest_snapshot(state, "opportunities") or {}).get("long_queries", []),
            "history": [], "notes": notes}


def cmd_candidates(args: Any) -> int:
    res = candidates(st.require_state(args))
    lines = ["%s: %d Kandidaten, %d freie Plätze, Datenlage %s" % (res["date"], len(res["candidates"]), res["slots"], res["mode"])]
    lines += res["notes"]
    for c in res["candidates"]:
        facts = ", ".join("%s=%s" % (k, v) for k, v in c["facts"].items() if k != "detail_de")
        lines.append("%s%s [%s] %s (%s)" % ("P1 " if c["p1"] else "", c["id"], c["action_type"], c["title_de"], facts))
    if res["long_queries"]:
        lines.append("Lange und Frage-Suchanfragen: %d (siehe --json)" % len(res["long_queries"]))
    cli.emit(res, args, "\n".join(lines))
    return cli.EXIT_OK


def main() -> int:
    p = cli.base_parser(__doc__, "example:\n  plan.py candidates --json")
    subs = cli.add_subcommands(p)
    cli.add_sub(subs, "candidates", "every possible action with its numbers, unranked").set_defaults(fn=cmd_candidates)
    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
