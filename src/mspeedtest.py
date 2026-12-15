#!/usr/bin/env python3
"""A small, dependency-free command-line client for speedtest.net servers.

This is an unofficial client. It discovers nearby Ookla Speedtest servers,
measures latency, and runs parallel HTTP download and upload transfers.
Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import socket
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass

VERSION = "0.1.3"
SERVER_LIST_URL = "https://www.speedtest.net/api/js/servers"
USER_AGENT = f"mspeedtest/{VERSION} (+https://www.speedtest.net)"
DOWNLOAD_SIZES = (350, 500, 750, 1000, 1500, 2000, 2500, 3000, 3500, 4000)


@dataclass
class Server:
    id: str
    name: str
    country: str
    sponsor: str
    host: str
    url: str
    distance_km: float | None = None

    @property
    def base_url(self) -> str:
        # The server-list URL normally ends in /speedtest/upload.php.
        if self.url.endswith("/upload.php"):
            return self.url[: -len("/upload.php")]
        return self.url.rstrip("/")

    @property
    def label(self) -> str:
        place = ", ".join(part for part in (self.name, self.country) if part)
        return f"{self.sponsor} ({place})" if place else self.sponsor


def _request(url: str, timeout: float = 15.0) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_servers(search: str | None = None, limit: int = 10) -> list[Server]:
    params = {"engine": "js", "limit": str(limit), "https_functional": "true"}
    if search:
        params["search"] = search
    url = f"{SERVER_LIST_URL}?{urllib.parse.urlencode(params)}"
    raw = json.loads(_request(url).decode("utf-8"))
    servers: list[Server] = []
    for item in raw:
        try:
            distance = item.get("distance")
            servers.append(
                Server(
                    id=str(item["id"]),
                    name=str(item.get("name", "")),
                    country=str(item.get("country", "")),
                    sponsor=str(item.get("sponsor", "Unknown")),
                    host=str(item.get("host", "")),
                    url=str(item["url"]),
                    distance_km=float(distance) if distance is not None else None,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    if not servers:
        raise RuntimeError("speedtest.net returned no usable servers")
    return servers


def _connection(url: str, timeout: float) -> tuple[http.client.HTTPConnection, str]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"Unsupported server URL: {url}")
    cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    conn = cls(parts.hostname, parts.port, timeout=timeout)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    return conn, path


def measure_latency(server: Server, samples: int = 10) -> dict[str, float]:
    """Measure HTTP round-trip latency over one persistent connection."""
    url = f"{server.base_url}/latency.txt"
    conn, path = _connection(url, timeout=5.0)
    times: list[float] = []
    try:
        for i in range(samples):
            started = time.perf_counter()
            conn.request(
                "GET",
                f"{path}?x={time.time_ns()}-{i}",
                headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"},
            )
            response = conn.getresponse()
            response.read()
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if response.status >= 400:
                raise RuntimeError(f"latency request failed with HTTP {response.status}")
            # The first request includes connection and TLS setup.
            if i > 0:
                times.append(elapsed_ms)
    finally:
        conn.close()
    if not times:
        raise RuntimeError("no latency samples received")
    jitter = (
        statistics.mean(abs(b - a) for a, b in zip(times, times[1:]))
        if len(times) > 1
        else 0.0
    )
    return {
        "min_ms": min(times),
        "avg_ms": statistics.mean(times),
        "max_ms": max(times),
        "jitter_ms": jitter,
        "samples": len(times),
    }


class TransferCounter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.bytes = 0
        self.errors: list[str] = []

    def add(self, amount: int) -> None:
        with self._lock:
            self.bytes += amount

    def error(self, message: str) -> None:
        with self._lock:
            if len(self.errors) < 5:
                self.errors.append(message)


def _download_worker(
    server: Server,
    size: int,
    deadline: float,
    counter: TransferCounter,
    stop: threading.Event,
) -> None:
    path_base = f"{urllib.parse.urlsplit(server.base_url).path}/random{size}x{size}.jpg"
    while not stop.is_set() and time.monotonic() < deadline:
        conn = None
        try:
            conn, _ = _connection(server.base_url, timeout=10.0)
            conn.request(
                "GET",
                f"{path_base}?x={time.time_ns()}",
                headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"},
            )
            response = conn.getresponse()
            if response.status >= 400:
                raise RuntimeError(f"HTTP {response.status}")
            while not stop.is_set() and time.monotonic() < deadline:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                counter.add(len(chunk))
        except Exception as exc:  # keep other streams running
            if not stop.is_set():
                counter.error(str(exc))
            time.sleep(0.1)
        finally:
            if conn is not None:
                conn.close()


def _upload_worker(
    server: Server,
    payload: bytes,
    deadline: float,
    counter: TransferCounter,
    stop: threading.Event,
) -> None:
    path = f"{urllib.parse.urlsplit(server.base_url).path}/upload.php"
    while not stop.is_set() and time.monotonic() < deadline:
        conn = None
        try:
            conn, _ = _connection(server.base_url, timeout=15.0)
            conn.putrequest("POST", f"{path}?x={time.time_ns()}")
            conn.putheader("User-Agent", USER_AGENT)
            conn.putheader("Content-Type", "application/octet-stream")
            conn.putheader("Content-Length", str(len(payload)))
            conn.endheaders()
            view = memoryview(payload)
            offset = 0
            while offset < len(payload) and not stop.is_set() and time.monotonic() < deadline:
                block = view[offset : offset + 256 * 1024]
                conn.send(block)
                counter.add(len(block))
                offset += len(block)
            if offset == len(payload):
                response = conn.getresponse()
                response.read()
                if response.status >= 400:
                    raise RuntimeError(f"HTTP {response.status}")
        except Exception as exc:
            if not stop.is_set():
                counter.error(str(exc))
            time.sleep(0.1)
        finally:
            if conn is not None:
                conn.close()


def _server_host_port(server: Server) -> tuple[str, int]:
    host = server.host
    if ":" in host:
        name, _, port = host.rpartition(":")
        if port.isdigit():
            return name, int(port)
    parts = urllib.parse.urlsplit(server.url)
    return parts.hostname or host, parts.port or 8080


def _read_line(sock: socket.socket, limit: int = 4096) -> bytes:
    data = bytearray()
    while len(data) < limit:
        chunk = sock.recv(1)
        if not chunk:
            break
        data += chunk
        if chunk == b"\n":
            break
    return bytes(data)


def _tcp_connect(server: Server) -> socket.socket:
    host, port = _server_host_port(server)
    sock = socket.create_connection((host, port), timeout=10.0)
    sock.settimeout(15.0)
    sock.sendall(b"HI\n")
    greeting = _read_line(sock)
    if not greeting.startswith(b"HELLO"):
        sock.close()
        raise RuntimeError(f"unexpected greeting from server: {greeting[:80]!r}")
    return sock


def _tcp_download_worker(server, deadline, counter, stop) -> None:
    while not stop.is_set() and time.monotonic() < deadline:
        sock = None
        try:
            sock = _tcp_connect(server)
            while not stop.is_set() and time.monotonic() < deadline:
                # Ask for far more than one stream will move in the test
                # window; the connection is closed at the deadline.
                sock.sendall(b"DOWNLOAD 1000000000\n")
                remaining = 1_000_000_000
                while remaining > 0 and not stop.is_set() and time.monotonic() < deadline:
                    chunk = sock.recv(min(256 * 1024, remaining))
                    if not chunk:
                        raise ConnectionError("server closed the download stream")
                    counter.add(len(chunk))
                    remaining -= len(chunk)
        except Exception as exc:
            if not stop.is_set() and time.monotonic() < deadline:
                counter.error(str(exc))
                time.sleep(0.1)
        finally:
            if sock is not None:
                sock.close()


def _tcp_upload_worker(server, payload, deadline, counter, stop) -> None:
    while not stop.is_set() and time.monotonic() < deadline:
        sock = None
        try:
            sock = _tcp_connect(server)
            while not stop.is_set() and time.monotonic() < deadline:
                # The declared size includes the command line itself.
                total = len(payload)
                command = f"UPLOAD {total} 0\n".encode()
                sock.sendall(command)
                to_send = total - len(command)
                view = memoryview(payload)
                offset = 0
                while offset < to_send and not stop.is_set() and time.monotonic() < deadline:
                    block = view[offset : min(offset + 256 * 1024, to_send)]
                    sock.sendall(block)
                    counter.add(len(block))
                    offset += len(block)
                if offset < to_send:
                    break
                reply = _read_line(sock)
                if not reply.startswith(b"OK"):
                    raise RuntimeError(f"unexpected upload reply: {reply[:80]!r}")
        except Exception as exc:
            if not stop.is_set() and time.monotonic() < deadline:
                counter.error(str(exc))
                time.sleep(0.1)
        finally:
            if sock is not None:
                sock.close()


def measure_transfer(
    server: Server,
    direction: str,
    duration: float,
    threads: int,
    download_size: int,
    upload_mib: int,
    protocol: str = "auto",
    progress: bool = False,
) -> dict[str, object]:
    """Run a timed multi-stream transfer, discarding a short warm-up."""
    warmup = min(1.0, duration / 4.0)
    counter = TransferCounter()
    stop = threading.Event()
    started = time.monotonic()
    deadline = started + duration
    workers: list[threading.Thread] = []

    payload = os.urandom(upload_mib * 1024 * 1024) if direction == "upload" else b""
    use_tcp = protocol in ("auto", "tcp")
    for _ in range(threads):
        if direction == "download" and use_tcp:
            target = _tcp_download_worker
            args = (server, deadline, counter, stop)
        elif direction == "download":
            target = _download_worker
            args = (server, download_size, deadline, counter, stop)
        elif use_tcp:
            target = _tcp_upload_worker
            args = (server, payload, deadline, counter, stop)
        else:
            target = _upload_worker
            args = (server, payload, deadline, counter, stop)
        worker = threading.Thread(target=target, args=args, daemon=True)
        worker.start()
        workers.append(worker)

    # Let TCP slow-start and connection setup happen before measuring.
    show_progress = progress and sys.stdout.isatty()
    last_bytes = counter.bytes
    last_time = time.monotonic()
    spinner = "|/-\\"
    tick = 0

    def wait_until(when: float, phase: str) -> None:
        nonlocal last_bytes, last_time, tick
        while True:
            now = time.monotonic()
            if now >= when:
                return
            time.sleep(min(0.2, when - now))
            if show_progress:
                now = time.monotonic()
                current = counter.bytes
                elapsed = max(0.001, now - last_time)
                mbps = (current - last_bytes) * 8.0 / elapsed / 1_000_000.0
                last_bytes, last_time = current, now
                fraction = min(1.0, max(0.0, (now - started) / duration))
                width = 28
                filled = int(width * fraction)
                bar = "#" * filled + "-" * (width - filled)
                label = "Download" if direction == "download" else "Upload  "
                print(
                    f"\r{label} [{bar}] {fraction * 100:5.1f}% "
                    f"{mbps:8.2f} Mbps {spinner[tick % len(spinner)]} {phase}   ",
                    end="", flush=True,
                )
                tick += 1

    wait_until(started + warmup, "warm-up")
    measure_started = time.monotonic()
    bytes_at_start = counter.bytes
    last_bytes, last_time = bytes_at_start, measure_started
    wait_until(deadline, "measuring")
    measure_ended = time.monotonic()
    bytes_at_end = counter.bytes
    if show_progress:
        print("\r" + " " * 78 + "\r", end="", flush=True)
    stop.set()
    for worker in workers:
        worker.join(timeout=2.0)

    measured_bytes = max(0, bytes_at_end - bytes_at_start)
    measured_seconds = max(0.001, measure_ended - measure_started)
    mbps = measured_bytes * 8.0 / measured_seconds / 1_000_000.0
    if measured_bytes == 0:
        if protocol == "auto":
            return measure_transfer(
                server, direction, duration, threads, download_size, upload_mib,
                protocol="http", progress=progress,
            )
        detail = f": {counter.errors[0]}" if counter.errors else ""
        raise RuntimeError(f"{direction} transfer moved no data{detail}")
    return {
        "mbps": mbps,
        "bytes": measured_bytes,
        "seconds": measured_seconds,
        "threads": threads,
        "protocol": "tcp" if use_tcp else "http",
        "errors": counter.errors,
    }


def choose_server(servers: list[Server], quiet: bool = False) -> tuple[Server, dict[str, float]]:
    best: tuple[Server, dict[str, float]] | None = None
    first_error: Exception | None = None
    for server in servers:
        try:
            latency = measure_latency(server, samples=5)
        except Exception as exc:
            if first_error is None:
                first_error = exc
            continue
        if best is None or latency["avg_ms"] < best[1]["avg_ms"]:
            best = (server, latency)
    if best is None:
        detail = f" ({first_error})" if first_error else ""
        raise RuntimeError(f"could not reach any candidate server{detail}")
    return best


def print_servers(servers: list[Server]) -> None:
    for server in servers:
        distance = f"{server.distance_km:6.1f} km" if server.distance_km is not None else "     ? km"
        print(f"{server.id:>8}  {distance}  {server.label}  [{server.host}]")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mspeedtest",
        description="Measure latency, download, and upload using speedtest.net servers.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    parser.add_argument("-l", "--list", action="store_true", help="list nearby servers and exit")
    parser.add_argument("--search", metavar="TEXT", help="search servers by place or sponsor")
    parser.add_argument("-s", "--server", metavar="ID", help="use this server ID")
    parser.add_argument("--servers", type=int, default=10, metavar="N", help="candidate servers to consider (default: 10)")
    parser.add_argument("-t", "--threads", type=int, default=4, metavar="N", help="parallel streams (default: 4)")
    parser.add_argument("-d", "--duration", type=float, default=10.0, metavar="SECONDS", help="seconds per transfer direction (default: 10)")
    parser.add_argument("--download-size", type=int, choices=DOWNLOAD_SIZES, default=4000, help="random image size to request (default: 4000)")
    parser.add_argument("--upload-mib", type=int, default=8, metavar="MIB", help="MiB per upload request (default: 8)")
    parser.add_argument("--no-download", action="store_true", help="skip the download test")
    parser.add_argument("--no-upload", action="store_true", help="skip the upload test")
    parser.add_argument("--protocol", choices=("auto", "tcp", "http"), default="auto", help="transfer protocol (default: auto, raw TCP with HTTP fallback)")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.threads < 1 or args.servers < 1 or args.upload_mib < 1:
        print("error: --threads, --servers, and --upload-mib must be at least 1", file=sys.stderr)
        return 2
    if args.duration < 2:
        print("error: --duration must be at least 2 seconds", file=sys.stderr)
        return 2

    try:
        servers = fetch_servers(search=args.search, limit=max(args.servers, 50 if args.server else args.servers))
        if args.list:
            print_servers(servers[: args.servers])
            return 0

        if args.server:
            matches = [server for server in servers if server.id == str(args.server)]
            if not matches:
                # A server ID outside the nearby/search list may still be
                # findable by searching for the ID itself.
                servers = fetch_servers(search=str(args.server), limit=50)
                matches = [server for server in servers if server.id == str(args.server)]
            if not matches:
                raise RuntimeError(f"server ID {args.server} was not found")
            server = matches[0]
            latency = measure_latency(server)
        else:
            server, _ = choose_server(servers[: args.servers])
            latency = measure_latency(server)

        result: dict[str, object] = {
            "server": asdict(server),
            "latency": latency,
        }
        if not args.json:
            print(f"Server:   {server.label} [{server.id}]")
            if server.distance_km is not None:
                print(f"Distance: {server.distance_km:.1f} km")
            print(
                f"Ping:     {latency['avg_ms']:.2f} ms avg "
                f"({latency['min_ms']:.2f} min, jitter {latency['jitter_ms']:.2f} ms)"
            )

        if not args.no_download:
            if not args.json:
                print(f"Download: testing with {args.threads} streams...", flush=True)
            download = measure_transfer(
                server, "download", args.duration, args.threads, args.download_size, args.upload_mib, args.protocol, progress=not args.json
            )
            result["download"] = download
            if not args.json:
                print(f"Download: {download['mbps']:.2f} Mbps")

        if not args.no_upload:
            if not args.json:
                print(f"Upload:   testing with {args.threads} streams...", flush=True)
            upload = measure_transfer(
                server, "upload", args.duration, args.threads, args.download_size, args.upload_mib, args.protocol, progress=not args.json
            )
            result["upload"] = upload
            if not args.json:
                print(f"Upload:   {upload['mbps']:.2f} Mbps")

        if args.json:
            print(json.dumps(result, indent=2))
        return 0
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except (OSError, RuntimeError, ValueError, urllib.error.URLError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
