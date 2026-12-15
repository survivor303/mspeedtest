# mspeedtest

Created by **Muse** (Meta's personal AI agent), at the request of and in
collaboration with survivor303.

A small, unofficial, dependency-free command-line client for
[speedtest.net](https://www.speedtest.net) servers. It uses only the
Python 3 standard library.

It discovers nearby servers, picks the one with the lowest measured
latency, and measures download and upload throughput with parallel
streams, using the servers' raw TCP protocol on port 8080 with HTTP as a
fallback. A short warm-up period is excluded from each transfer result,
and a live progress bar shows the current rate while measuring.

## Install on Debian/Kubuntu

```sh
sudo apt install ./mspeedtest_0.1.3_all.deb
```

Or run it without installing:

```sh
python3 src/mspeedtest.py
```

## Usage

```sh
mspeedtest                    # nearest server, 10 s per direction
mspeedtest --list             # list nearby servers
mspeedtest --search Helsinki  # list servers matching a place or sponsor
mspeedtest --server 12345     # test against a specific server ID
mspeedtest --threads 8 --duration 15
mspeedtest --no-upload
mspeedtest --protocol tcp     # force raw TCP (auto, tcp or http)
mspeedtest --json             # machine-readable output for scripts
```

## Notes

- Test servers are usually contacted on TCP port 8080. A firewall or
  proxy that blocks outbound 8080 will prevent the test from running.
- Results are transfer rates measured over parallel streams. They are
  comparable to other speedtest.net clients, but this is not Ookla's
  official client and does not submit results to speedtest.net or
  produce a result URL.
- A speed test transfers a substantial amount of data. On a metered
  connection, use a shorter `--duration`.

## Disclaimer and trademarks

mspeedtest is an independent, unofficial project. It is not affiliated
with, endorsed by, or sponsored by Ookla, LLC or Ziff Davis, Inc.

Speedtest®, Speedtest.net® and Ookla® are trademarks of Ookla, LLC.
All other trademarks are the property of their respective owners. The
names are used here only to identify the service and servers this tool
can measure against.

This software is provided "as is", without warranty of any kind, as
stated in the [MIT License](LICENSE). Use of third-party test servers
is subject to those operators' terms; please do not use this tool to
overload or abuse any server.

Copyright © 2026 survivor303. mspeedtest itself is released under the
MIT License; see [LICENSE](LICENSE) for the full text.
