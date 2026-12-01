#!/usr/bin/env python3
"""Google Analytics 4 (Data API and Admin API): properties, data streams, reports, normalised snapshot.

Auth: twwa_lib.google_auth (shared login from google_login.py, GOOGLE_APPLICATION_CREDENTIALS or
GOOGLE_ACCESS_TOKEN), scope analytics.readonly; the Google user or service account needs the Viewer role on
the property (or its account). The snapshot is what `opportunities.py` joins with Search Console: organic
landing pages with sessions, engagement and key events, channel mix, key events by name. GA4 numbers are
smaller than Search Console clicks when visitors decline consent; the snapshot keeps both views so that the
gap itself is visible. Without credentials: use the official Google Analytics MCP (run_report) interactively
and treat the step as "nicht geprüft". Windows end 3 days before today, like the Search Console windows."""
from __future__ import annotations

import os
import sys
import urllib.parse
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from twwa_lib import cli, connect, google_auth, state as st  # noqa: E402

DATA_API = "https://analyticsdata.googleapis.com/v1beta"
ADMIN_API = "https://analyticsadmin.googleapis.com/v1beta"
SCOPE = ["https://www.googleapis.com/auth/analytics.readonly"]
ORGANIC = "Organic Search"
PAGE = 10000


def _token() -> str:
    try:
        return google_auth.access_token(SCOPE)
    except google_auth.NoCredentials as ex:
        cli.die(cli.EXIT_NOCREDS, "%s\nFallback: query the property interactively with the Google Analytics MCP (run_report)." % ex)
    return ""


def norm_property(value: Optional[str]) -> Optional[str]:
    """'123456789', 'properties/123456789' -> 'properties/123456789'."""
    if not value:
        return None
    v = str(value).strip()
    if v.startswith("properties/"):
        v = v[len("properties/"):]
    if not v.isdigit():
        return None
    return "properties/" + v


def _prop(args: Any, state: Optional[Any]) -> str:
    raw = getattr(args, "property", None)
    if not raw and state is not None:
        raw = ((st.load_config(state).get("connectors") or {}).get("ga4") or {}).get("property")
    p = norm_property(raw)
    if not p:
        cli.die(cli.EXIT_USAGE, "Set --property (e.g. properties/123456789) or connectors.ga4.property in config.json "
                                "(google_connect.py discover --write finds it)")
    return p  # type: ignore[return-value]


# ------------------------------------------------------------------------------------------------ admin

def account_summaries(token: str) -> List[Dict[str, Any]]:
    """Every GA4 property the credentials can see: [{property, name, account, account_name}]."""
    out: List[Dict[str, Any]] = []
    page = ""
    while True:
        url = ADMIN_API + "/accountSummaries?pageSize=200" + (("&pageToken=" + page) if page else "")
        res = connect.get_json(url, token)
        for acc in res.get("accountSummaries", []):
            for ps in acc.get("propertySummaries", []):
                out.append({"property": ps.get("property"), "name": ps.get("displayName"),
                            "account": acc.get("account"), "account_name": acc.get("displayName")})
        page = res.get("nextPageToken") or ""
        if not page:
            return out


def web_streams(token: str, prop: str) -> List[Dict[str, Any]]:
    res = connect.get_json("%s/%s/dataStreams?pageSize=200" % (ADMIN_API, prop), token)
    out = []
    for s in res.get("dataStreams", []):
        w = s.get("webStreamData") or {}
        if w.get("defaultUri"):
            out.append({"uri": w["defaultUri"], "measurement_id": w.get("measurementId"), "name": s.get("displayName")})
    return out


# -------------------------------------------------------------------------------------------------- data

def run_report(token: str, prop: str, start: str, end: str, dims: List[str], metrics: List[str],
               dimension_filter: Optional[Dict[str, Any]] = None, order_by_metric: Optional[str] = None,
               max_rows: int = 50000) -> Dict[str, Any]:
    """All rows of one report (paged) plus the metadata flags that matter for reading the numbers."""
    rows: List[Dict[str, Any]] = []
    flags: Dict[str, Any] = {"thresholded": False, "other_row": False}
    offset = 0
    while True:
        body: Dict[str, Any] = {"dateRanges": [{"startDate": start, "endDate": end}],
                                "dimensions": [{"name": d} for d in dims], "metrics": [{"name": m} for m in metrics],
                                "limit": min(PAGE, max_rows - offset), "offset": offset, "keepEmptyRows": False}
        if dimension_filter:
            body["dimensionFilter"] = dimension_filter
        if order_by_metric:
            body["orderBys"] = [{"metric": {"metricName": order_by_metric}, "desc": True}]
        res = connect.get_json("%s/%s:runReport" % (DATA_API, prop), token, "POST", body)
        meta = res.get("metadata") or {}
        flags["thresholded"] = flags["thresholded"] or bool(meta.get("subjectToThresholding"))
        flags["other_row"] = flags["other_row"] or bool(meta.get("dataLossFromOtherRow"))
        batch = res.get("rows") or []
        for r in batch:
            row = {d: v.get("value") for d, v in zip(dims, r.get("dimensionValues", []))}
            for m, v in zip(metrics, r.get("metricValues", [])):
                row[m] = _num(v.get("value"))
            rows.append(row)
        offset += len(batch)
        if len(batch) < PAGE or offset >= max_rows or offset >= int(res.get("rowCount") or 0):
            return {"rows": rows, "flags": flags}


def _num(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return int(f) if f == int(f) else round(f, 4)


def path_of(page: Optional[str]) -> str:
    """Landing page or full URL -> path without query (join key between GA4 and Search Console)."""
    if not page:
        return ""
    parts = urllib.parse.urlsplit(page)
    return parts.path or "/"


def normalise(channels: List[Dict[str, Any]], pages: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Raw report rows -> snapshot payload (pure, tested)."""
    totals = {"sessions": 0, "engaged_sessions": 0, "key_events": 0, "users": 0}
    ch_out = []
    for r in channels:
        ch_out.append({"channel": r.get("sessionDefaultChannelGroup"), "sessions": r.get("sessions", 0),
                       "engaged_sessions": r.get("engagedSessions", 0), "key_events": r.get("keyEvents", 0), "users": r.get("totalUsers", 0)})
        totals["sessions"] += r.get("sessions", 0)
        totals["engaged_sessions"] += r.get("engagedSessions", 0)
        totals["key_events"] += r.get("keyEvents", 0)
        totals["users"] += r.get("totalUsers", 0)
    agg: Dict[str, Dict[str, Any]] = {}
    for r in pages:
        k = path_of(r.get("landingPage"))
        a = agg.setdefault(k, {"page": k, "sessions": 0, "engaged_sessions": 0, "key_events": 0, "_dur": 0.0})
        a["sessions"] += r.get("sessions", 0)
        a["engaged_sessions"] += r.get("engagedSessions", 0)
        a["key_events"] += r.get("keyEvents", 0)
        a["_dur"] += r.get("userEngagementDuration", 0)
    pg_out = []
    for a in agg.values():
        s = a["sessions"]
        a["engagement_rate"] = round(a["engaged_sessions"] / s, 3) if s else None
        a["avg_engagement_s"] = round(a.pop("_dur") / s, 1) if s else None
        pg_out.append(a)
    pg_out.sort(key=lambda a: -a["sessions"])
    ev_out = sorted(({"event": r.get("eventName"), "key_events": r.get("keyEvents", 0), "count": r.get("eventCount", 0)}
                     for r in events if r.get("keyEvents", 0) > 0), key=lambda e: -e["key_events"])
    organic = next((c for c in ch_out if c["channel"] == ORGANIC), None)
    return {"totals": totals, "channels": sorted(ch_out, key=lambda c: -(c["sessions"] or 0)), "organic": organic,
            "organic_pages": pg_out, "key_events_by_name": ev_out}


def pull(token: str, prop: str, start: str, end: str) -> Dict[str, Any]:
    ch = run_report(token, prop, start, end, ["sessionDefaultChannelGroup"], ["sessions", "engagedSessions", "keyEvents", "totalUsers"])
    org_filter = {"filter": {"fieldName": "sessionDefaultChannelGroup", "stringFilter": {"matchType": "EXACT", "value": ORGANIC}}}
    pg = run_report(token, prop, start, end, ["landingPage"], ["sessions", "engagedSessions", "keyEvents", "userEngagementDuration"],
                    dimension_filter=org_filter, order_by_metric="sessions", max_rows=5000)
    ev = run_report(token, prop, start, end, ["eventName"], ["eventCount", "keyEvents"], order_by_metric="keyEvents", max_rows=200)
    out = normalise(ch["rows"], pg["rows"], ev["rows"])
    out["data_flags"] = {"thresholded": any(x["flags"]["thresholded"] for x in (ch, pg, ev)),
                         "other_row": any(x["flags"]["other_row"] for x in (ch, pg, ev))}
    return out


# ---------------------------------------------------------------------------------------------- commands

def cmd_properties(args: Any) -> int:
    res = account_summaries(_token())
    human = "\n".join("%-22s %-40s %s" % (r["property"], r["name"], r["account_name"]) for r in res) or "Keine GA4-Properties sichtbar (Zugriff beim Kunden anfragen)."
    cli.emit(res, args, human)
    return cli.EXIT_OK


def cmd_streams(args: Any) -> int:
    state = st.find_state(".")
    cli.emit(web_streams(_token(), _prop(args, state)), args)
    return cli.EXIT_OK


def cmd_report(args: Any) -> int:
    state = st.find_state(".")
    start, end = connect.gsc_window(args.days)
    res = run_report(_token(), _prop(args, state), start, end, args.dims.split(","), args.metrics.split(","),
                     order_by_metric=args.metrics.split(",")[0], max_rows=args.limit)
    cli.emit(res["rows"], args)
    return cli.EXIT_OK


def cmd_snapshot(args: Any) -> int:
    state = st.require_state(args)
    prop = _prop(args, state)
    start, end = connect.gsc_window(args.days)
    payload = pull(_token(), prop, start, end)
    payload["property"] = prop
    path = connect.write_snapshot(state, "ga4", payload, "api", (start, end))
    org = payload.get("organic") or {}
    cli.emit({"snapshot": path, "organic_sessions": org.get("sessions"), "key_events": payload["totals"]["key_events"]}, args,
             "GA4 snapshot: %s (%s organische Sitzungen, %s Key Events gesamt)" % (path, org.get("sessions", 0), payload["totals"]["key_events"]))
    return cli.EXIT_OK


def main() -> int:
    p = cli.base_parser(__doc__, "example:\n  ga4.py snapshot --property properties/123456789")
    subs = cli.add_subcommands(p)
    cli.add_sub(subs, "properties", "GA4 properties the credentials can read").set_defaults(fn=cmd_properties)
    sp = cli.add_sub(subs, "streams", "web data streams (site address) of one property")
    sp.add_argument("--property", default=None)
    sp.set_defaults(fn=cmd_streams)
    sp = cli.add_sub(subs, "report", "raw Data API report")
    sp.add_argument("--property", default=None)
    sp.add_argument("--days", type=int, default=28)
    sp.add_argument("--dims", default="sessionDefaultChannelGroup")
    sp.add_argument("--metrics", default="sessions,keyEvents")
    sp.add_argument("--limit", type=int, default=1000)
    sp.set_defaults(fn=cmd_report)
    sp = cli.add_sub(subs, "snapshot", "write snapshots/<date>/ga4.json")
    sp.add_argument("--property", default=None)
    sp.add_argument("--days", type=int, default=90)
    sp.set_defaults(fn=cmd_snapshot)
    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
