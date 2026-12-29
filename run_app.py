"""Windows-friendly launcher: start the local AI model + Bombifind server and open the UI.

Usage:
    python run_app.py [--host 127.0.0.1] [--port 8765] [--llm-port 8766] [--no-llm]

Starts two local services in background threads:
  1. local_llm_server (Qwen2.5-1.5B-Instruct, free, on GPU if available)
  2. bombifind_server (AG-UI + browser chat)
Then opens http://127.0.0.1:<port>/ui in the default browser.
Press Ctrl+C to stop everything.
"""

import argparse
import threading
import time
import webbrowser

import uvicorn

import local_llm_server
from bombifind_server import app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--llm-port", type=int, default=8766)
    parser.add_argument("--no-llm", action="store_true")
    args = parser.parse_args()

    if not args.no_llm:
        llm_cfg = uvicorn.Config(
            local_llm_server.app, host=args.host, port=args.llm_port, log_level="warning"
        )
        llm_server = uvicorn.Server(llm_cfg)
        threading.Thread(target=llm_server.run, daemon=True).start()
        print("Loading local AI model (Qwen2.5-1.5B-Instruct)...", flush=True)

    cfg = uvicorn.Config(app, host=args.host, port=args.port, log_level="warning")
    server = uvicorn.Server(cfg)
    threading.Thread(target=server.run, daemon=True).start()
    time.sleep(2.0)
    url = f"http://{args.host}:{args.port}/ui"
    webbrowser.open(url)
    print(f"Bombifind UI opening at {url}")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
