#!/usr/bin/env python3
"""Find the Search Console property and the GA4 property of a client with one Google login.

`inventory` lists everything the login can see (agency-wide, one row per site). `discover` matches the client
in the current repo (config.site.url) to its Search Console property and GA4 property; `--write` stores them in
config.connectors.gsc.property and config.connectors.ga4.property. A client that does not show up has not
added the agency Google account yet: the output says which access to request. Nothing is written when the match
is ambiguous."""
from __future__ import annotations

import os
import sys
import urllib.parse
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from twwa_lib import cli, connect, google_auth, state as st  # noqa: E402
import ga4  # noqa: E402

GSC_API = "https://www.googleapis.com/webmasters/v3"
SCOPES = list(google_auth.LOGIN_SCOPES)


def _token() -> str:
    try:
        return google_auth.access_token(SCOPES)
    except google_auth.NoCredentials as ex:
        cli.die(cli.EXIT_NOCREDS, str(ex))
    return ""


def host_of(url: Optional[str]) -> str:
    """Site address -> lowercase host without www and port ('' when none)."""
    if not url:
        return ""
    u = url if "://" in url else "https://" + url
    h = (urllib.parse.urlsplit(u).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def match_gsc(sites: List[Dict[str, Any]], host: str) -> List[Dict[str, Any]]:
    """Search Console entries that cover ``host``. Domain properties first, then URL-prefix properties."""
    out = []
    for s in sites:
        url = s.get("siteUrl") or ""
        level = s.get("permissionLevel")
        if level == "siteUnverifiedUser":
            continue
        if url.startswith("sc-domain:"):
            d = url[len("sc-domain:"):].lower()
            if host == d or host.endswith("." + d):
                out.append({"property": url, "kind": "domain", "permission": level})
        elif host_of(url) == host:
            out.append({"property": url, "kind": "url-prefix", "permission": level})
    out.sort(key=lambda m: (m["kind"] != "domain", m["property"]))
    return out


def match_ga4(props: List[Dict[str, Any]], host: str) -> List[Dict[str, Any]]:
    """GA4 properties with a web stream on ``host`` (props carry 'streams' from ga4.web_streams)."""
    out = []
    for p in props:
        hit = [s for s in p.get("streams", []) if host_of(s.get("uri")) == host]
        if hit:
            out.append({"property": p["property"], "name": p.get("name"), "account": p.get("account_name"),
                        "stream": hit[0]["uri"]})
    return out


def gsc_sites(token: str) -> List[Dict[str, Any]]:
    return connect.get_json(GSC_API + "/sites", token).get("siteEntry", [])


def ga4_properties(token: str, with_streams: bool = True) -> List[Dict[str, Any]]:
    props = ga4.account_summaries(token)
    if with_streams:
        for p in props:
            try:
                p["streams"] = ga4.web_streams(token, p["property"])
            except SystemExit:  # a property without stream access must not stop the inventory
                p["streams"] = []
    return props


def build_inventory(sites: List[Dict[str, Any]], props: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One row per host: its Search Console entries and GA4 properties."""
    rows: Dict[str, Dict[str, Any]] = {}
    for s in sites:
        url = s.get("siteUrl") or ""
        h = url[len("sc-domain:"):].lower() if url.startswith("sc-domain:") else host_of(url)
        r = rows.setdefault(h, {"host": h, "gsc": [], "ga4": []})
        r["gsc"].append({"property": url, "permission": s.get("permissionLevel")})
    for p in props:
        for st_ in p.get("streams", []):
            h = host_of(st_.get("uri"))
            if h:
                r = rows.setdefault(h, {"host": h, "gsc": [], "ga4": []})
                r["ga4"].append({"property": p["property"], "name": p.get("name")})
    return sorted(rows.values(), key=lambda r: r["host"])


def _pick(matches: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The single clear match: one candidate, or one domain property among URL-prefix ones."""
    if len(matches) == 1:
        return matches[0]
    domains = [m for m in matches if m.get("kind") == "domain"]
    return domains[0] if len(domains) == 1 else None


def cmd_inventory(args: Any) -> int:
    token = _token()
    rows = build_inventory(gsc_sites(token), ga4_properties(token, with_streams=True))
    human = "\n".join("%-34s GSC: %-34s GA4: %s" % (r["host"], ", ".join(g["property"] for g in r["gsc"]) or "-",
                                                    ", ".join(g["property"] for g in r["ga4"]) or "-") for r in rows) or "Nothing visible yet: add the agency Google account to the client properties."
    cli.emit(rows, args, human)
    return cli.EXIT_OK


def cmd_discover(args: Any) -> int:
    state = st.require_state(args)
    cfg = st.load_config(state)
    host = host_of(args.host or (cfg.get("site") or {}).get("url"))
    if not host:
        cli.die(cli.EXIT_USAGE, "Set config.site.url (or pass --host example.de) so that the client can be matched")
    token = _token()
    gsc_m = match_gsc(gsc_sites(token), host)
    ga_m = match_ga4(ga4_properties(token, with_streams=True), host)
    gsc_pick, ga_pick = _pick(gsc_m), _pick(ga_m)
    res: Dict[str, Any] = {"host": host, "gsc": {"matches": gsc_m, "chosen": gsc_pick["property"] if gsc_pick else None},
                           "ga4": {"matches": ga_m, "chosen": ga_pick["property"] if ga_pick else None}, "written": False, "todo": []}
    if not gsc_m:
        res["todo"].append("Search Console: ask the client to add the agency Google account (Settings > Users and permissions, Full or Restricted)")
    elif not gsc_pick:
        res["todo"].append("Search Console: several properties match; set connectors.gsc.property by hand")
    if not ga_m:
        res["todo"].append("GA4: ask the client to add the agency Google account (Admin > Property access management, Viewer), or no GA4 stream is on this domain")
    elif not ga_pick:
        res["todo"].append("GA4: several properties match; set connectors.ga4.property by hand")
    if args.write and (gsc_pick or ga_pick):
        cfg_path = state / "config.json"
        raw = st.load_json(cfg_path, {}) or {}
        conn = raw.setdefault("connectors", {})
        if gsc_pick:
            conn.setdefault("gsc", {})["property"] = gsc_pick["property"]
        if ga_pick:
            conn.setdefault("ga4", {})["property"] = ga_pick["property"]
        st.save_json(cfg_path, raw)
        res["written"] = True
    human = "%s\n  Search Console: %s\n  GA4:            %s%s%s" % (
        host, res["gsc"]["chosen"] or "nicht gefunden", res["ga4"]["chosen"] or "nicht gefunden",
        ("\n  gespeichert in config.json" if res["written"] else ("\n  (nichts geschrieben; --write speichert die Treffer)" if (gsc_pick or ga_pick) else "")),
        "".join("\n  TODO: " + t for t in res["todo"]))
    cli.emit(res, args, human)
    return cli.EXIT_OK if (gsc_pick and ga_pick) else cli.EXIT_FAIL


def main() -> int:
    p = cli.base_parser(__doc__, "example:\n  google_connect.py discover --write")
    subs = cli.add_subcommands(p)
    cli.add_sub(subs, "inventory", "every Search Console site and GA4 property the login can see, joined by host").set_defaults(fn=cmd_inventory)
    sp = cli.add_sub(subs, "discover", "match this client to its Search Console and GA4 property")
    sp.add_argument("--host", default=None, help="override config.site.url")
    sp.add_argument("--write", action="store_true", help="store clear matches in config.connectors")
    sp.set_defaults(fn=cmd_discover)
    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
