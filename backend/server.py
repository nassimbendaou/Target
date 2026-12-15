"""Start the local Target API and supervise its per-run workers."""

import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import diagnostics
from .api import make_handler
from .auth import AuthManager
from .jobs import TargetApp
from .monitoring import load_token
from .passages_ranker import configured_reranker

ROOT = Path(__file__).resolve().parent.parent


def main():
    ansible_bin = shutil.which("ansible-playbook")
    if not ansible_bin:
        raise SystemExit(
            "ansible-playbook is required; run with nix develop --command python server.py"
        )
    try:
        monitoring_token = load_token()
    except (OSError, ValueError):
        raise SystemExit("Cannot read a valid TARGET_MONITORING_TOKEN_FILE") from None
    try:
        diagnostics_token = diagnostics.load_token()
    except (OSError, ValueError):
        raise SystemExit("Cannot read a valid TARGET_DIAGNOSTICS_TOKEN_FILE") from None
    try:
        diagnostics.require_distinct(monitoring_token, diagnostics_token)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    server = ThreadingHTTPServer(("127.0.0.1", 8000), BaseHTTPRequestHandler)
    app = TargetApp(ROOT / ".data" / "target.sqlite3", ansible_bin)
    server.RequestHandlerClass = make_handler(
        app,
        AuthManager(app.store),
        monitoring_token,
        diagnostics_token,
        passages_ranker=configured_reranker(),
    )
    print("Target API is ready at http://127.0.0.1:8000", flush=True)
    try:
        app.start_scheduler()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        server.server_close()


if __name__ == "__main__":
    main()
