"""Windows-friendly launcher: start the Bombifind server and open the browser UI.

Usage:
    python run_app.py [--host 127.0.0.1] [--port 8765]

It starts uvicorn in a background thread on the Bombifind app and opens
http://127.0.0.1:<port>/ui in the default browser. The server must run
on the same machine; the SQLite database is opened read-only.
"""

import argparse
import threading
import time
import webbrowser

import uvicorn

from bombifind_server import app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    config = uvicorn.Config(app, host=args.host, port=args.port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    time.sleep(1.0)
    url = f"http://{args.host}:{args.port}/ui"
    webbrowser.open(url)
    print(f"Bombifind UI opening at {url}")
    # Keep the launcher alive; Ctrl+C stops everything.
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
