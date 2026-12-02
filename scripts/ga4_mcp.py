#!/usr/bin/env python3
"""Start the official Google Analytics MCP with the shared Google login.

`.mcp.json` runs this instead of `uvx` directly: the login path is resolved here, so it also works on Windows,
where `HOME` is usually not set. An existing GOOGLE_APPLICATION_CREDENTIALS (service account) is kept."""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Dict, List, Mapping

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from twwa_lib import google_auth  # noqa: E402

PACKAGE = "analytics-mcp@1.1.0"
# nothing published after this moment is installed; move it forward only together with a review of the update
FROZEN = "2026-12-02T00:00:00Z"


def command(args: List[str]) -> List[str]:
    return ["uvx", "--exclude-newer", FROZEN] + args + [PACKAGE]


def mcp_env(environ: Mapping[str, str]) -> Dict[str, str]:
    env = dict(environ)
    env.setdefault("GOOGLE_APPLICATION_CREDENTIALS", google_auth.default_credentials_path())
    return env


def main() -> int:
    # stdin and stdout are inherited: the MCP protocol runs straight through
    return subprocess.call(command([]) + sys.argv[1:], env=mcp_env(os.environ))


if __name__ == "__main__":
    sys.exit(main())
