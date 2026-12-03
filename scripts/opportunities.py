#!/usr/bin/env python3
"""Opportunity detection from the client's own data: striking-distance queries, CTR outliers, uncovered clusters,
prune candidates, cannibalisation, long and question queries, GA4 findings (missing key events, money pages without conversions, low
engagement, Search Console vs GA4 gap), review velocity gap, seasonal triggers, changed sources and a missing
monthly project report. Writes snapshots/<date>/opportunities.json for plan.py."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from twwa_lib import cli, connect, spend, state as st  # noqa: E402


def _curve() -> Dict[str, Any]:
    return st.load_json(spend.DATA_DIR / "ctr-curve.json", {}) or {}


def expected_ctr(pos: float, curve: Dict[str, Any]) -> float:
    pts = sorted((int(k), v) for k, v in curve.get("by_position", {}).items())
    for p, v in pts:
        if pos <= p:
            return v
    return pts[-1][1] if pts else 0.0


def long_queries(rows: List[Dict[str, Any]], cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Long and question queries with the page that currently answers them (principle P7). Grouping by meaning is the
    model's job. A price word also counts as the tail of a German compound ("dachsanierungskosten")."""
    lt = cfg["thresholds"]["longtail"]
    words, tails = set(lt["question_words"]), tuple(lt["compound_tails"])
    agg: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        q = (r.get("query") or "").lower().strip()
        if not q or r.get("branded"):
            continue
        tokens = q.split()
        question = any(t in words or t.endswith(tails) for t in tokens)
        if len(tokens) < lt["min_words"] and not question:
            continue
        a = agg.setdefault(q, {"query": q, "impressions": 0, "clicks": 0, "weighted": 0.0, "pages": {}, "question": question})
        a["impressions"] += r.get("impressions") or 0
        a["clicks"] += r.get("clicks") or 0
        a["weighted"] += (r.get("position") or 0) * (r.get("impressions") or 0)
        if r.get("page"):
            a["pages"][r["page"]] = a["pages"].get(r["page"], 0) + (r.get("impressions") or 0)
    out = [{"query": a["query"], "impressions": a["impressions"], "clicks": a["clicks"],
            "position": round(a["weighted"] / a["impressions"], 1) if a["impressions"] else None,
            "page": max(a["pages"], key=a["pages"].get) if a["pages"] else None, "question": a["question"]} for a in agg.values()]
    return sorted(out, key=lambda i: (-i["impressions"], i["query"]))[:lt["max_items"]]


def cannibalisation(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    byq: Dict[str, Dict[str, Dict[str, float]]] = {}
    for r in rows:
        if not r.get("query") or not r.get("page") or r.get("branded"):
            continue
        a = byq.setdefault(r["query"], {}).setdefault(r["page"].split("#")[0], {"imp": 0, "pos": 0.0})
        a["imp"] += r["impressions"]
        a["pos"] += r["position"] * r["impressions"]
    out = []
    for q, pages in byq.items():
        tot = sum(p["imp"] for p in pages.values())
        big = [(u, p["imp"], p["pos"] / p["imp"]) for u, p in pages.items() if p["imp"] and p["imp"] >= 0.2 * tot]
        if len(big) >= 2 and abs(big[0][2] - big[1][2]) <= 10 and tot >= 50:
            big.sort(key=lambda x: x[2])
            out.append({"query": q, "pages": [{"page": u, "impressions": i, "position": round(p, 1)} for u, i, p in big],
                        "owner_page": big[0][0], "advice_de": "eine Seite als Eigentümer festlegen; die andere differenzieren, verlinken oder zusammenführen"})
    return out


def ga4_items(cfg: Dict[str, Any], gsc: Optional[Dict[str, Any]], ga: Dict[str, Any]) -> List[Dict[str, Any]]:
    """GA4 detectors (pure): missing key events, money pages with organic visits but no key event, pages that lose
    visitors at once, and the gap between Search Console clicks and GA4 organic sessions (consent, broken tag)."""
    th = (cfg.get("thresholds") or {}).get("ga4") or {}
    min_s = th.get("min_page_sessions", 30)
    items: List[Dict[str, Any]] = []
    totals = ga.get("totals") or {}
    pages = ga.get("organic_pages") or []
    if not totals.get("key_events") and totals.get("sessions", 0) >= min_s:
        items.append(dict(kind="no_key_events", action_type="tracking_fix", priority_group=1,
                          reason_de="GA4 zählt keine Key Events: Formular-Absendungen und Klicks auf die Telefonnummer als Key Event einrichten, sonst bleibt jede Wirkung unsichtbar"))
    else:
        money = {("/" + m.strip("/")) if m.strip("/") else "/" for m in (cfg.get("site") or {}).get("money_pages") or ["/"]}
        for pg in pages:
            if pg["page"] in money and pg["sessions"] >= min_s and not pg["key_events"]:
                items.append(dict(kind="traffic_no_conversion", action_type="cro_change", priority_group=3, page=pg["page"], sessions=pg["sessions"],
                                  reason_de="%s: %d organische Besuche, aber keine Anfrage als Key Event. Anfrageweg (Formular, Telefon, Button) über dem Falz prüfen" % (pg["page"], pg["sessions"])))
    low = [p for p in pages if p["sessions"] >= min_s and p.get("engagement_rate") is not None and p["engagement_rate"] < th.get("low_engagement_rate", 0.3)]
    for pg in sorted(low, key=lambda p: -p["sessions"])[:5]:
        items.append(dict(kind="low_engagement", action_type="onpage_rewrite", priority_group=3, page=pg["page"], sessions=pg["sessions"],
                          engagement_rate=pg["engagement_rate"],
                          reason_de="%s: nur %.0f %% der organischen Besuche bleiben aktiv. Einstieg und direkte Antwort auf die Suchabsicht prüfen" % (pg["page"], 100 * pg["engagement_rate"])))
    clicks = sum(r.get("clicks", 0) for r in (gsc or {}).get("rows", []))
    org = (ga.get("organic") or {}).get("sessions", 0)
    if gsc and clicks >= th.get("tracking_gap_min_clicks", 100) and org < clicks * th.get("tracking_gap_ratio", 0.5):
        items.append(dict(kind="tracking_gap", action_type=None, priority_group=6, clicks=clicks, sessions=org,
                          reason_de="GA4 sieht %d organische Sitzungen bei %d Klicks in der Search Console: meist fehlende Einwilligung, selten ein defektes Tag. GA4-Zahlen nur als Richtung lesen, Tag und Einwilligungsmodus prüfen" % (org, clicks)))
    return items


def detect(state: Path) -> Dict[str, Any]:
    cfg, b = st.load_config(state), st.load_business(state) or {}
    gsc = st.load_latest_snapshot(state, "gsc")
    out: Dict[str, Any] = {"date": st.today(), "items": [], "long_queries": [], "not_checked": []}
    add = lambda **kw: out["items"].append(kw)  # noqa: E731
    if gsc:
        out["long_queries"] = long_queries(gsc.get("rows", []), cfg)
        curve = _curve()
        agg: Dict[tuple, Dict[str, float]] = {}
        for r in gsc.get("rows", []):
            if r.get("query") and r.get("page"):
                a = agg.setdefault((r["query"], r["page"]), {"c": 0, "i": 0, "p": 0.0, "branded": r.get("branded")})
                a["c"] += r["clicks"]
                a["i"] += r["impressions"]
                a["p"] += r["position"] * r["impressions"]
        for (q, page), a in agg.items():
            if not a["i"]:
                continue
            pos = a["p"] / a["i"]
            if 8 <= pos <= 20 and a["i"] >= 50:
                add(kind="striking_distance", action_type="page_refresh", priority_group=6, query=q, page=page, impressions=a["i"],
                    position=round(pos, 1), reason_de="Position %.1f bei %d Impressionen: Seite mit Belegen und Antworten ausbauen" % (pos, a["i"]))
            exp = expected_ctr(pos, curve)
            if a["i"] >= curve.get("min_impressions", 100) and not a["branded"] and pos <= 10 and a["c"] / a["i"] < exp * curve.get("outlier_share", 0.5):
                add(kind="ctr_outlier", action_type="onpage_rewrite", priority_group=3, query=q, page=page, ctr=round(a["c"] / a["i"], 4),
                    expected=exp, reason_de="CTR %.1f %% statt erwartet ~%.1f %%: Title und Beschreibung schärfen (Ort, Leistung, Beleg)" % (100 * a["c"] / a["i"], 100 * exp))
        for c in cannibalisation(gsc.get("rows", [])):
            add(kind="cannibalisation", action_type="page_consolidate", priority_group=6, query=c["query"], pages=c["pages"], reason_de=c["advice_de"])
    else:
        out["not_checked"].append("gsc")
    ga = st.load_latest_snapshot(state, "ga4")
    if ga:
        out["items"] += ga4_items(cfg, gsc, ga)
    else:
        out["not_checked"].append("ga4")
    for c in (st.load_json(state / "keywords.json", {}) or {}).get("clusters", []):
        if c.get("target") and not c.get("target_page"):
            add(kind="uncovered_cluster", action_type="new_page" if cfg.get("tier") == "scale" else "onpage_rewrite", priority_group=6,
                cluster=c["id"], queries=c.get("queries", [])[:3],
                reason_de="Keine Zielseite für %s" % ", ".join(c.get("queries", [])[:2]))
    try:
        from page_gates import prune_candidates  # type: ignore
        pr = prune_candidates(state, cfg)
        for cand in pr.get("candidates", []):
            add(kind="prune", action_type="page_consolidate", priority_group=6, page=cand.get("page") or cand.get("url"),
                reason_de="90+ Tage ohne Klicks und Anfragen: zusammenführen")
    except Exception as ex:  # noqa: BLE001
        out["not_checked"].append("prune (%s)" % ex)
    gbp = st.load_latest_snapshot(state, "gbp")
    if gbp:
        rev = gbp.get("reviews") or {}
        if rev.get("last_90") is not None and rev["last_90"] < 3:
            add(kind="review_velocity", action_type="review_engine", priority_group=4, value=rev["last_90"],
                reason_de="Nur %d neue Bewertungen in 90 Tagen (Ziel: mindestens 1 pro Monat)" % rev["last_90"])
        prof = gbp.get("profile") or {}
        # only judge fields the snapshot carries: a manual export without them is "not checked", not "empty"
        missing = [label for key, label in (("hours", "Öffnungszeiten"), ("services", "Leistungen")) if key in prof and not prof[key]]
        if missing:
            add(kind="gbp_profile_gap", action_type="gbp_content_edit", priority_group=2,
                reason_de="Im Business Profile fehlen: %s (nur echte Angaben des Inhabers eintragen)" % ", ".join(missing))
    else:
        out["not_checked"].append("gbp")
    ai_control = (cfg.get("checks") or {}).get("search_ai_control")
    if ai_control != "included":
        add(kind="ai_control_unchecked", action_type=None, priority_group=3,
            reason_de=("Website ist von den KI-Funktionen der Google-Suche ausgeschlossen: mit dem Inhaber klären"
                       if ai_control == "excluded" else
                       "Search Console > Einstellungen > Search generative AI control prüfen und in config.checks.search_ai_control eintragen"))
    seas = (st.load_json(spend.DATA_DIR / "seasonality.json", {}) or {}).get("trades", {}).get(b.get("trade") or "", {})
    month = st.today_date().month
    if seas and seas.get("prepare_month") == month:
        add(kind="seasonal", action_type="page_refresh", priority_group=6, topics=seas.get("topics_de"),
            reason_de="Saison beginnt bald: %s jetzt aktualisieren" % ", ".join(seas.get("topics_de", [])))
    if (cfg.get("owner_input") or {}).get("monthly_project_report"):
        inbox = state / "evidence" / "inbox"
        recent = [f for f in inbox.glob("*") if f.is_file() and (st.today_date() - st.parse_date(f.name[:7] + "-01")).days <= 45] if inbox.is_dir() else []
        if not recent and not any(p.name[:7] == st.today()[:7] for p in (state / "evidence" / "projects").glob("*.json")):
            add(kind="missing_project_report", action_type=None, priority_group=6,
                reason_de="Kein Projektbericht diesen Monat: Fotos und 3 Sätze beim Inhaber anfragen")
    for f in (st.load_json(state / "evidence" / "facts.json", {}) or {}).get("facts", []) if isinstance(st.load_json(state / "evidence" / "facts.json", {}), dict) else []:
        if f.get("changed_on") and f.get("changed_on") >= st.today()[:7]:
            add(kind="source_changed", action_type="page_refresh", priority_group=6, fact=f.get("id"), reason_de="Quelle geändert: %s prüfen" % f.get("claim"))
    return out


def cmd_detect(args: Any) -> int:
    state = st.require_state(args)
    res = detect(state)
    path = st.snapshot_dir(state) / "opportunities.json"
    st.save_json(path, res)
    cli.emit(res, args, "\n".join("%-22s %s" % (i["kind"], i["reason_de"]) for i in res["items"]) +
             ("\nnicht geprüft: %s" % ", ".join(res["not_checked"]) if res["not_checked"] else "") + "\n-> %s" % path)
    return cli.EXIT_OK


def cmd_cannibalisation(args: Any) -> int:
    state = st.require_state(args)
    gsc = st.load_latest_snapshot(state, "gsc")
    if not gsc:
        cli.die(cli.EXIT_NOCREDS, "no GSC snapshot: run gsc.py snapshot (or --from-csv)")
    res = cannibalisation(gsc.get("rows", []))
    cli.emit(res, args, "\n".join("%s: %s" % (c["query"], ", ".join("%s (Pos. %s)" % (p["page"], p["position"]) for p in c["pages"])) for c in res) or "Keine Kannibalisierung gefunden.")
    return cli.EXIT_FAIL if res else cli.EXIT_OK


def main() -> int:
    p = cli.base_parser(__doc__, "example:\n  opportunities.py detect")
    subs = cli.add_subcommands(p)
    cli.add_sub(subs, "detect", "all detectors -> snapshots/<date>/opportunities.json").set_defaults(fn=cmd_detect)
    cli.add_sub(subs, "cannibalisation", "own pages competing for one query").set_defaults(fn=cmd_cannibalisation)
    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
