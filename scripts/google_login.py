#!/usr/bin/env python3
"""One Google login for Search Console and GA4 (read only), shared with the official Google Analytics MCP.

`setup` prints the one-time Google Cloud steps. `login` opens a browser, signs the operator in on a loopback
address (PKCE, no copy and paste) and writes a standard authorized-user file with the refresh token to
~/.config/twwa-growth/google-credentials.json (mode 600, never inside a repository). `status` checks the
login without printing it. `logout` deletes it (and `--revoke` also revokes it at Google).

The operator account only needs to be added once as a user on each client's Search Console property and GA4
property; it then sees every client. Tokens and the client secret are never printed."""
from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import json
import os
import secrets
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from twwa_lib import cli, google_auth, http  # noqa: E402

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = google_auth.TOKEN_URL
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"

# Where `login` looks for the OAuth client when --client-json is not given. The bundled file is for private
# distribution only: Google's API terms do not allow developer credentials in open source projects.
USER_CLIENT = os.path.expanduser("~/.config/twwa-growth/client_secret.json")
BUNDLED_CLIENT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "oauth_client.json")

SETUP = """One-time setup (agency side, about 10 minutes, free):

1. console.cloud.google.com: create a project (any name, e.g. "twwa-growth"). It belongs to the agency, not to a client.
2. APIs and services > Library: enable "Google Search Console API", "Google Analytics Data API",
   "Google Analytics Admin API".
3. Google Auth Platform: Branding (app name, support e-mail, developer e-mail; leave logo and links empty),
   Audience = External, add the agency Google account under "Test users". Two ways to run it:
   - Status "Testing" (no verification, nothing to submit): works, but Google expires the login 7 days after
     each sign-in. Run `login` again about once a week; `status` shows the age.
   - Status "In production" ("Publish app"): no 7-day expiry. Google may ask for verification (video, privacy
     page) to remove the "unverified app" warning; for your own account you can skip verification and click
     Advanced > continue at sign-in. Re-run `login` after publishing, a login made in Testing still expires.
   The scopes are read only (webmasters.readonly, analytics.readonly). Add them under Data Access.
4. Google Auth Platform > Clients > Create client > Application type "Desktop app" (not "Web application").
   Download the JSON and keep it outside every repository (e.g. ~/.config/twwa-growth/client_secret.json).
5. python3 scripts/google_login.py login   (finds that file by itself; on Windows use `py`)
   On every further computer: copy the file to the same place and run `login`.

Per client (client side, 2 minutes, once):
- Search Console > Settings > Users and permissions > Add user: your agency Google account, permission "Full" or "Restricted".
- Analytics > Admin > Property access management > add your agency Google account with role "Viewer".
  (Account-level access also covers every property below it.)
Then: python3 scripts/google_connect.py discover --write   (inside the client repo)

Unattended runs (weekly routine, CI): create one service account per client in the same project, add its e-mail to that
client's properties the same way, and point GOOGLE_APPLICATION_CREDENTIALS at its key file. The service account
login never expires. See references/google-access.md."""


# ---------------------------------------------------------------------------------------------- pure helpers

def pkce_pair() -> Tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode("ascii")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def read_client(path: str) -> Dict[str, str]:
    """Return {client_id, client_secret, project_id} from a downloaded OAuth client JSON (Desktop app)."""
    with open(os.path.expanduser(path), "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    block = raw.get("installed") or raw.get("web")
    if not block or not block.get("client_id") or not block.get("client_secret"):
        raise ValueError("%s is not an OAuth client JSON (expected an 'installed' block with client_id and client_secret). "
                         "Create the client with application type 'Desktop app'." % path)
    if "installed" not in raw:
        raise ValueError("This is a 'Web application' client, which needs fixed redirect addresses. In Google Auth Platform > Clients "
                         "create a new client of type 'Desktop app' and download its JSON.")
    return {"client_id": block["client_id"], "client_secret": block["client_secret"], "project_id": block.get("project_id") or ""}


def find_client_json(explicit: Optional[str] = None) -> str:
    """--client-json, else TWWA_GOOGLE_CLIENT, else the user's config folder, else the bundled client."""
    named = explicit or os.environ.get("TWWA_GOOGLE_CLIENT")
    if named:
        return named
    for path in (USER_CLIENT, BUNDLED_CLIENT):
        if os.path.isfile(path):
            return path
    raise ValueError("No OAuth client found. Put the Desktop app client JSON at %s (once per computer), then run "
                     "login again. No client yet: run `google_login.py setup`." % USER_CLIENT)


def auth_url(client_id: str, redirect_uri: str, challenge: str, state: str, scopes: Tuple[str, ...] = google_auth.LOGIN_SCOPES) -> str:
    q = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(scopes),
         "access_type": "offline", "prompt": "consent", "code_challenge": challenge, "code_challenge_method": "S256", "state": state}
    return AUTH_URL + "?" + urllib.parse.urlencode(q)


def credentials_blob(client: Dict[str, str], refresh_token: str) -> Dict[str, str]:
    blob = {"type": "authorized_user", "client_id": client["client_id"], "client_secret": client["client_secret"],
            "refresh_token": refresh_token, "twwa_issued_at": _dt.date.today().isoformat()}
    if client.get("project_id"):
        blob["quota_project_id"] = client["project_id"]
    return blob


def write_credentials(path: str, blob: Dict[str, str]) -> str:
    path = os.path.expanduser(path)
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(blob, fh)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return path


def exchange_code(client: Dict[str, str], code: str, verifier: str, redirect_uri: str) -> Dict[str, Any]:
    body = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                                   "redirect_uri": redirect_uri, "client_id": client["client_id"],
                                   "client_secret": client["client_secret"]}).encode("ascii")
    try:
        r = http.fetch(TOKEN_URL, method="POST", data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    except http.FetchError as ex:
        raise RuntimeError("Could not reach Google to finish the sign-in (%s). Check the connection; on a Mac with python.org Python run "
                           "'Install Certificates.command' once." % ex)
    try:
        data = r.json() or {}
    except ValueError:
        data = {}
    if r.status != 200 or not data.get("refresh_token"):
        why = data.get("error_description") or data.get("error") or ("HTTP %s" % r.status)
        raise RuntimeError("Google did not issue a refresh token (%s). Sign in again; if the app is in status 'Testing' "
                           "or the account already granted access, remove the app at myaccount.google.com/permissions first." % why)
    return data


# ------------------------------------------------------------------------------------------- loopback server

def _make_handler(result: Dict[str, str], expected_state: str, done: threading.Event) -> Any:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if "code" in q or "error" in q:
                if q.get("state", [""])[0] != expected_state:
                    result["error"] = "state mismatch"
                elif "error" in q:
                    result["error"] = q["error"][0]
                else:
                    result["code"] = q["code"][0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<html><body style='font-family:sans-serif'><h3>twwa-growth: signed in.</h3>"
                                 "<p>You can close this tab and return to the terminal.</p></body></html>".encode("utf-8"))
                done.set()
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *a: Any) -> None:  # silence request logging
            return

    return Handler


def run_loopback(client: Dict[str, str], open_browser: bool, timeout: int = 300,
                 scopes: Tuple[str, ...] = google_auth.LOGIN_SCOPES) -> Dict[str, Any]:
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(24)
    result: Dict[str, str] = {}
    done = threading.Event()
    server = HTTPServer(("127.0.0.1", 0), _make_handler(result, state, done))
    redirect = "http://127.0.0.1:%d" % server.server_address[1]
    url = auth_url(client["client_id"], redirect, challenge, state, tuple(scopes))
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    print("Open this address in the browser and sign in with your Google account:\n\n  %s\n" % url, file=sys.stderr)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    try:
        if not done.wait(timeout):
            raise RuntimeError("No sign-in within %d seconds." % timeout)
    finally:
        server.shutdown()
        server.server_close()
    if result.get("error"):
        raise RuntimeError("Sign-in failed: %s" % result["error"])
    return exchange_code(client, result["code"], verifier, redirect)


# ------------------------------------------------------------------------------------------------ commands

def cmd_setup(args: Any) -> int:
    cli.emit({"steps": SETUP.splitlines()}, args, SETUP)
    return cli.EXIT_OK


def cmd_login(args: Any) -> int:
    try:
        client = read_client(find_client_json(args.client_json))
    except (OSError, ValueError) as ex:
        cli.die(cli.EXIT_USAGE, str(ex))
    try:
        tokens = run_loopback(client, open_browser=not args.no_browser, timeout=args.timeout)
    except RuntimeError as ex:
        cli.die(cli.EXIT_REMOTE, str(ex))
    granted = set((tokens.get("scope") or "").split())
    missing = [s for s in google_auth.LOGIN_SCOPES if s not in granted]
    path = write_credentials(args.out or google_auth.default_credentials_path(), credentials_blob(client, tokens["refresh_token"]))
    res = {"credentials": path, "scopes": sorted(granted), "missing_scopes": missing, "quota_project": client.get("project_id") or None}
    human = "Login saved to %s (mode 600).\nScopes: %s" % (path, ", ".join(sorted(granted)) or "unknown")
    if missing:
        human += "\nMISSING scopes: %s. Tick every permission box at the consent screen and sign in again." % ", ".join(missing)
    human += "\nNext: python3 scripts/google_connect.py inventory"
    cli.emit(res, args, human)
    return cli.EXIT_FAIL if missing else cli.EXIT_OK


def cmd_status(args: Any) -> int:
    path = os.path.expanduser(args.file or google_auth.default_credentials_path())
    res: Dict[str, Any] = {"file": path, "exists": os.path.isfile(path), "usable": False}
    if not res["exists"] and not (os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or os.environ.get("GOOGLE_ACCESS_TOKEN")):
        res["hint"] = "no login: run google_login.py setup, then login"
        cli.emit(res, args, "No Google login found (%s).\n%s" % (path, res["hint"]))
        return cli.EXIT_NOCREDS
    try:
        tok = google_auth.access_token(google_auth.LOGIN_SCOPES, token_file=path)
    except google_auth.NoCredentials as ex:
        res["error"] = str(ex)
        cli.emit(res, args, str(ex))
        return cli.EXIT_NOCREDS
    info = http.fetch(TOKENINFO_URL, method="POST", data=urllib.parse.urlencode({"access_token": tok}).encode("ascii"),
                      headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    scopes = set(((info.json() or {}).get("scope") or "").split()) if info.ok else set()
    res.update({"usable": True, "scopes": sorted(scopes), "missing_scopes": [s for s in google_auth.LOGIN_SCOPES if scopes and s not in scopes]})
    try:
        with open(path, "r", encoding="utf-8") as fh:
            issued = (json.load(fh) or {}).get("twwa_issued_at")
        if issued:
            res["login_age_days"] = (_dt.date.today() - _dt.date.fromisoformat(issued)).days
    except (OSError, ValueError):
        pass
    try:
        res["file_mode"] = oct(os.stat(path).st_mode & 0o777)
    except OSError:
        pass
    age = res.get("login_age_days")
    note = ""
    if age is not None:
        note = "\nLogin is %d day(s) old. An app in status 'Testing' loses the login after 7 days: run login again then." % age
        if age >= 6:
            note += " It is due now."
    cli.emit(res, args, "Google login works. Scopes: %s%s%s" % (", ".join(sorted(scopes)) or "not reported",
                                                              ("\nMISSING: " + ", ".join(res["missing_scopes"])) if res["missing_scopes"] else "", note))
    return cli.EXIT_FAIL if res["missing_scopes"] else cli.EXIT_OK


def cmd_logout(args: Any) -> int:
    path = os.path.expanduser(args.file or google_auth.default_credentials_path())
    if not os.path.isfile(path):
        cli.emit({"removed": False}, args, "No login file at %s." % path)
        return cli.EXIT_OK
    revoked: Optional[bool] = None
    if args.revoke:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                rt = (json.load(fh) or {}).get("refresh_token")
            r = http.fetch(REVOKE_URL, method="POST", data=urllib.parse.urlencode({"token": rt}).encode("ascii"),
                           headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)
            revoked = r.ok
        except (OSError, ValueError, http.FetchError):
            revoked = False
    os.unlink(path)
    cli.emit({"removed": True, "revoked": revoked}, args, "Login file removed%s." % ("" if revoked is None else (", revoked at Google" if revoked else ", revoke failed (remove the app at myaccount.google.com/permissions)")))
    return cli.EXIT_OK


def main() -> int:
    p = cli.base_parser(__doc__, "example:\n  google_login.py login")
    subs = cli.add_subcommands(p)
    cli.add_sub(subs, "setup", "print the one-time Cloud project steps and the per-client access steps").set_defaults(fn=cmd_setup)
    sp = cli.add_sub(subs, "login", "browser sign-in; writes the shared login file")
    sp.add_argument("--client-json", default=None,
                    help="OAuth client JSON of type Desktop app (default: found automatically)")
    sp.add_argument("--out", default=None, help="login file (default ~/.config/twwa-growth/google-credentials.json)")
    sp.add_argument("--no-browser", action="store_true", help="only print the address")
    sp.add_argument("--timeout", type=int, default=300)
    sp.set_defaults(fn=cmd_login)
    sp = cli.add_sub(subs, "status", "check that the login works and has both scopes")
    sp.add_argument("--file", default=None)
    sp.set_defaults(fn=cmd_status)
    sp = cli.add_sub(subs, "logout", "delete the login file")
    sp.add_argument("--file", default=None)
    sp.add_argument("--revoke", action="store_true", help="also revoke the refresh token at Google")
    sp.set_defaults(fn=cmd_logout)
    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
