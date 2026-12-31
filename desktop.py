"""Desktop launcher for LeakLens.

Uses `pywebview` for a native OS desktop window if installed; otherwise starts
the private local Flask server on localhost and opens your browser automatically.
"""
from __future__ import annotations

import socket
import threading
import time
import webbrowser

from app import app


def _find_free_port(preferred: int = 5055) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _run_server(port: int) -> None:
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)


def main() -> None:
    port = _find_free_port(5055)
    url = f"http://127.0.0.1:{port}"
    server_thread = threading.Thread(target=_run_server, args=(port,), daemon=True)
    server_thread.start()
    time.sleep(0.8)

    try:
        import webview  # type: ignore

        print(f"Launching LeakLens Desktop window at {url} ...")
        webview.create_window("LeakLens — Private Bank & UPI Auditor", url, width=1320, height=860, min_size=(920, 620))
        webview.start()
    except ImportError:
        print(f"LeakLens running locally at {url}")
        print("Tip: Install 'pywebview' (`pip install pywebview`) for a native borderless desktop window.")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\nLeakLens stopped cleanly.")


if __name__ == "__main__":
    main()
