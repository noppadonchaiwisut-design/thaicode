#!/usr/bin/env python3
"""Zero-Dependency local HTTP server for ThaiCode v1.0.2 Static Web Playground.

Serves ``web/`` via ``ThreadingHTTPServer`` with Cross-Origin Isolation headers
(``COOP: same-origin`` + default ``COEP: require-corp``) required for
``SharedArrayBuffer`` and Pyodide's ``setInterruptBuffer()`` soft-interrupt
mechanism across all browsers including Safari.
"""

from __future__ import annotations

import argparse
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT: Path = Path(__file__).resolve().parent.parent
DEFAULT_WEB_DIR: Path = REPO_ROOT / "web"
DEFAULT_HOST: str = "127.0.0.1"
DEFAULT_PORT: int = 8765
VALID_COEP_MODES: tuple[str, ...] = ("require-corp", "credentialless", "none")

EXTRA_MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".wasm": "application/wasm",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".zip": "application/zip",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".thc": "text/plain; charset=utf-8",
}


def make_handler_class(
    directory: Path | str,
    *,
    coep_mode: str = "require-corp",
    quiet: bool = False,
) -> type[SimpleHTTPRequestHandler]:
    """Create a ``SimpleHTTPRequestHandler`` subclass configured with COOP/COEP headers."""
    if coep_mode not in VALID_COEP_MODES:
        raise ValueError(
            f"Unsupported coep_mode {coep_mode!r}; expected one of {VALID_COEP_MODES}"
        )
    served_dir = str(Path(directory).resolve())

    class ThaiCodeWebHandler(SimpleHTTPRequestHandler):
        extensions_map = {
            **SimpleHTTPRequestHandler.extensions_map,
            **EXTRA_MIME_TYPES,
        }

        def __init__(self, *args: object, **kwargs: object) -> None:
            kwargs.setdefault("directory", served_dir)
            super().__init__(*args, **kwargs)  # type: ignore[arg-type]

        def end_headers(self) -> None:
            if coep_mode != "none":
                self.send_header("Cross-Origin-Opener-Policy", "same-origin")
                self.send_header("Cross-Origin-Embedder-Policy", coep_mode)
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("Permissions-Policy", "cross-origin-isolated=(self)")
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def log_message(self, format: str, *args: object) -> None:
            if not quiet:
                super().log_message(format, *args)

    return ThaiCodeWebHandler


def create_server(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    directory: Path | str = DEFAULT_WEB_DIR,
    coep_mode: str = "require-corp",
    quiet: bool = False,
) -> ThreadingHTTPServer:
    """Instantiate a ``ThreadingHTTPServer`` serving ``directory`` with COOP/COEP."""
    handler_cls = make_handler_class(directory, coep_mode=coep_mode, quiet=quiet)
    return ThreadingHTTPServer((host, port), handler_cls)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Serve ThaiCode v1.0.2 Static Web Playground locally with COOP/COEP headers."
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"Bind address (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"TCP port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=DEFAULT_WEB_DIR,
        help="Static directory to serve (default: web/)",
    )
    parser.add_argument(
        "--coep",
        choices=VALID_COEP_MODES,
        default="require-corp",
        help="Cross-Origin-Embedder-Policy value (default: require-corp)",
    )
    args = parser.parse_args(argv)

    web_dir = args.dir.resolve()
    if not web_dir.is_dir():
        print(f"Error: directory does not exist: {web_dir}", file=sys.stderr)
        return 1

    server = create_server(
        host=args.host,
        port=args.port,
        directory=web_dir,
        coep_mode=args.coep,
    )
    actual_host, actual_port = server.server_address[:2]
    print(f"ThaiCode Static Web Playground Server")
    print(f"  URL       : http://{actual_host}:{actual_port}/")
    print(f"  Directory : {web_dir}")
    if args.coep != "none":
        print(f"  Headers   : COOP=same-origin, COEP={args.coep} (SharedArrayBuffer enabled)")
    else:
        print(f"  Headers   : COOP/COEP disabled (Fallback worker.terminate() mode)")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
