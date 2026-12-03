#!/usr/bin/env python3
"""Cycle planner. `candidates` gathers every possible action (audit findings, own-data opportunities, teardown backlog)
with the numbers behind it and does not rank: the model picks, judging this site and niche (references/principles.md).
`decide` checks the model's pick against the hard rules (known ids, free slots, P1 first, a reason with numbers), writes it
to decisions.jsonl and prints the `twwa_actions.py propose` line for each; the next `candidates` shows what came of it.
Teardown work needs a teardown younger than 35 days; at most `caps.proposals_per_cycle` minus open proposals."""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
import urllib.parse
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


def _actions(state: Path) -> Dict[str, Dict[str, Any]]:
    import twwa_actions  # type: ignore
    return twwa_actions.load_actions(state)


def _same_action(action: Dict[str, Any], candidate_id: str, action_type: str, title: str) -> bool:
    """By candidate id: titles repeat across pages and carry numbers that change. Title only for actions proposed without one."""
    if action.get("candidate"):
        return action["candidate"] == candidate_id
    return action.get("type") == action_type and action.get("title_de") == title[:120]


def history(state: Path, limit: int = 5) -> List[Dict[str, Any]]:
    """The last decisions, each pick with what became of it (state and measured verdict, when it was proposed)."""
    acts = _actions(state)
    out = st.read_jsonl(state / "decisions.jsonl")[-limit:]
    for decision in out:
        for item in decision.get("selected", []):
            matches = [a for a in acts.values() if _same_action(a, item.get("id", ""), item.get("action_type", ""), item.get("title_de", ""))]
            if matches:
                last = matches[-1]
                item["action_state"] = last.get("state")
                if last.get("verdict"):
                    item["verdict"] = last["verdict"]
    return out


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

    acts = _actions(state)
    in_work = {aid: a for aid, a in acts.items() if a.get("state") in ("proposed", "approved", "shipped")}
    offered = {aid: a for aid, a in acts.items() if a.get("state") == "blocked" and a.get("state_reason") == "scope"}
    todo = []
    for c in found.values():
        def linked(group: Dict[str, Dict[str, Any]]) -> List[str]:
            return [aid for aid, a in group.items() if _same_action(a, c["id"], c["action_type"], c["title_de"])]
        if linked(in_work):
            notes.append("Schon in Arbeit (%s): %s" % (linked(in_work)[0], c["title_de"]))
        elif linked(offered):
            notes.append("Als Angebot beim Inhaber (%s): %s" % (linked(offered)[0], c["title_de"]))
        else:
            todo.append(c)

    return {"date": st.today(), "slots": max(0, caps.get("proposals_per_cycle", 5) - open_proposals(state)),
            "mode": "little_data" if little else "data", "candidates": todo,
            "long_queries": (st.load_latest_snapshot(state, "opportunities") or {}).get("long_queries", []),
            "history": history(state), "notes": notes}


def page_paths(pages: List[str]) -> List[str]:
    """Actions store site paths ("/leistung"): IndexNow, the page cap and the before/after measurement expect them."""
    return list(dict.fromkeys(urllib.parse.urlsplit(u).path or "/" for u in pages if u))


def validate_decision(doc: Any, cands: Dict[str, Any]) -> List[str]:
    """Hard rules for a pick; empty list = valid. What is worth doing stays the model's judgement."""
    if not isinstance(doc, dict) or not isinstance(doc.get("selected"), list):
        return ["selected must be a list in a JSON object"]
    errs: List[str] = []
    if not str(doc.get("deferred_de") or "").strip():
        errs.append("deferred_de is required: say what waits and why")
    known = {c["id"]: c for c in cands["candidates"]}
    picked: List[str] = []
    for n, item in enumerate(doc["selected"], 1):
        if not isinstance(item, dict):
            errs.append("selected[%d] must be an object" % n)
            continue
        cid = item.get("id")
        if not isinstance(cid, str) or cid not in known:
            errs.append("unknown candidate id: %r (run `plan.py candidates --json`)" % (cid,))
        elif cid in picked:
            errs.append("%s is selected twice" % cid)
        else:
            picked.append(cid)
        for key in ("why_de", "numbers_de", "expected_de"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                errs.append("selected[%d].%s is required" % (n, key))
        if item.get("confidence") not in ("high", "medium", "low"):
            errs.append("selected[%d].confidence must be high, medium or low" % n)
        days = item.get("check_after_days")
        if not isinstance(days, int) or isinstance(days, bool) or days <= 0:
            errs.append("selected[%d].check_after_days must be a whole number of days above 0" % n)
        principles = item.get("principles", [])
        if not isinstance(principles, list) or not all(isinstance(x, str) and re.match(r"^P\d+$", x) for x in principles):
            errs.append("selected[%d].principles must be a list like [\"P7\"]" % n)
    if len(doc["selected"]) > cands["slots"]:
        errs.append("%d selected but only %d free slots" % (len(doc["selected"]), cands["slots"]))
    import twwa_actions  # type: ignore
    edited: Dict[str, str] = {}
    for cid in picked:
        if known[cid]["action_type"] not in twwa_actions.CONTENT_TYPES:
            continue
        for page in page_paths(known[cid]["pages"]):
            if page in edited:
                errs.append("one content edit per page: %s and %s both change %s; pick one and name both queries in why_de" % (edited[page], cid, page))
            edited[page] = cid
    p1 = [c["id"] for c in cands["candidates"] if c["p1"]]
    if sum(1 for i in picked if i in p1) < min(len(p1), cands["slots"]):
        errs.append("P1 findings come first; not selected: %s" % ", ".join(i for i in p1 if i not in picked))
    return errs


def propose_line(c: Dict[str, Any], item: Dict[str, Any]) -> str:
    args = ["--type", c["action_type"], "--title-de", c["title_de"][:120], "--metric", METRIC.get(c["action_type"], "gsc.clicks"),
            "--hypothesis", "%s Erwartung: %s" % (item["why_de"].strip(), item["expected_de"].strip()),
            "--window", str(item["check_after_days"]), "--candidate", c["id"]]
    for page in page_paths(c["pages"])[:5]:
        args += ["--pages", page]
    if c["queries"]:
        args += ["--queries", ",".join(c["queries"][:5])]
    if c["source"] == "finding":
        args += ["--findings", c["ref"]]
    if c["p1"]:
        args.append("--p1")
    if c["scope_proposal"]:
        args += ["--as-proposal", "--adds-page"]
    # only the plugin path may expand; titles and queries come from outside text and stay literal
    return 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/twwa_actions.py" propose ' + " ".join(shlex.quote(a) for a in args)


def cmd_decide(args: Any) -> int:
    state = st.require_state(args)
    st.require_not_stopped(state)
    try:
        doc = json.loads(Path(args.file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        cli.die(cli.EXIT_USAGE, "Cannot read the decision JSON %s: %s" % (args.file, exc))
    cands = candidates(state)
    errs = validate_decision(doc, cands)
    if errs:
        cli.die(cli.EXIT_USAGE, "Decision rejected, nothing written:\n  " + "\n  ".join(errs))
    known = {c["id"]: c for c in cands["candidates"]}
    selected = [dict(item, action_type=known[item["id"]]["action_type"], title_de=known[item["id"]]["title_de"]) for item in doc["selected"]]
    st.append_jsonl(state / "decisions.jsonl", {"date": st.today(), "mode": cands["mode"], "selected": selected, "deferred_de": doc["deferred_de"]})
    lines = [propose_line(known[item["id"]], item) for item in doc["selected"]]
    cli.emit({"ok": True, "selected": len(selected), "propose_cmds": lines}, args, "\n".join(lines) or "Nichts ausgewählt (notiert).")
    return cli.EXIT_OK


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
    sp = cli.add_sub(subs, "decide", "check and record the model's pick, print the propose lines")
    sp.add_argument("--file", required=True, help="decision JSON: selected[{id, why_de, numbers_de, confidence, expected_de, check_after_days, principles}], deferred_de")
    sp.set_defaults(fn=cmd_decide)
    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
