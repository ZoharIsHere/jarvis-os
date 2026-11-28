"""Entry point: `python -m core` (dev) or the frozen jarvis-core sidecar."""
from __future__ import annotations

import asyncio
import json
import logging
import logging.handlers
import os
import secrets
import socket
import sys

PORTS = range(47800, 47810)


def bind_first_free(host: str = "127.0.0.1") -> socket.socket:
    last: OSError | None = None
    for port in PORTS:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((host, port))
            s.set_inheritable(True)
            return s
        except OSError as exc:
            last = exc
            s.close()
    raise RuntimeError(f"no free port in {PORTS.start}-{PORTS.stop - 1}") from last


def configure_logging() -> None:
    from core.memory.db import data_dir
    from core.security.redact import install_log_redaction

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        logdir = data_dir() / "logs"
        logdir.mkdir(exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(
            logdir / "core.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"))
    except OSError:
        pass
    for h in handlers:
        h.setFormatter(fmt)
        root.addHandler(h)
    install_log_redaction(root)
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def serve() -> None:
    import uvicorn
    from core.app.server import create_app

    token = secrets.token_hex(32)
    sock = bind_first_free()
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(token), log_level="warning", access_log=False,
                                           ws_max_size=1 << 20, lifespan="on"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started and not task.done():
        await asyncio.sleep(0.05)
    if server.started:
        sys.stdout.write("JARVIS_READY " + json.dumps({"port": port, "token": token},
                                                     separators=(",", ":")) + "\n")
        sys.stdout.flush()
        if os.environ.get("JARVIS_DEV") == "1":
            print(f"[dev] http://127.0.0.1:{port}  X-Jarvis-Token: {token}", file=sys.stderr)
    await task


def main() -> int:
    configure_logging()
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass
    except RuntimeError as exc:
        print(f"jarvis-core: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
