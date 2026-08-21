from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

import uvicorn


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def listening_socket(host: str, port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(2048)
    return sock


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one FastAPI process on local and service ports.")
    parser.add_argument("--local-host", default="127.0.0.1")
    parser.add_argument("--local-port", type=int, default=8000)
    parser.add_argument("--service-host", default="0.0.0.0")
    parser.add_argument("--service-port", type=int, default=8100)
    args = parser.parse_args()
    sockets = [listening_socket(args.local_host, args.local_port)]
    if (args.service_host, args.service_port) != (args.local_host, args.local_port):
        sockets.append(listening_socket(args.service_host, args.service_port))
    config = uvicorn.Config("backend.api.gateway:app", log_level="info")
    uvicorn.Server(config).run(sockets=sockets)


if __name__ == "__main__":
    main()
