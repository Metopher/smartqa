"""Start SmartQA with one click: run this file (VS Code's Run button, or `python start.py`).

It starts the API server, which also serves the built React app, on the first
free port from 8000 up, and opens SmartQA in your browser. Stop it with Ctrl+C.

Needs Postgres running (Postgres.app) and backend/.env filled in. If the page
is blank, build the frontend once:  cd frontend && npm install && npm run build
"""

import socket
import sys
import threading
import webbrowser
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
FRONTEND_DIST = BACKEND.parent / "frontend" / "dist"


def free_port(start=8000, tries=50):
    """Return the first port from `start` that nothing else is listening on."""
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError(f"No free port between {start} and {start + tries - 1}")


def main():
    """Pick a port, explain what is running, open the browser, and serve until Ctrl+C."""
    import uvicorn

    sys.stdout.reconfigure(line_buffering=True)   # show our messages immediately
    sys.path.insert(0, str(BACKEND))        # so `api` and `core` import from any folder
    port = free_port()
    url = f"http://localhost:{port}"
    print(f"\n  SmartQA is starting on {url}")
    print(f"  API docs: {url}/docs")
    if not FRONTEND_DIST.exists():
        print("  Note: the web app isn't built yet. Run once: cd frontend && npm install && npm run build")
    print("  Stop with Ctrl+C\n")

    threading.Timer(2.0, webbrowser.open, args=[url]).start()   # after the server is up
    uvicorn.run("api.main:app", host="127.0.0.1", port=port, app_dir=str(BACKEND))


if __name__ == "__main__":
    main()
