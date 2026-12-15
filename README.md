# mspeedtest

Created by **Muse** (Meta's personal AI agent), at the request of and in
collaboration with Janne Granstrom.

A small, unofficial, dependency-free command-line client for
[speedtest.net](https://www.speedtest.net) servers. It uses only the
Python 3 standard library.

It discovers nearby servers, picks the one with the lowest measured
latency, and measures download and upload throughput with parallel HTTP
streams. A short warm-up period is excluded from each transfer result.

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
mspeedtest --json             # machine-readable output for scripts
```

## Notes

- Test servers are usually contacted on TCP port 8080. A firewall or
  proxy that blocks outbound 8080 will prevent the test from running.
- Results are HTTP transfer rates. They are comparable to other
  speedtest.net clients, but this is not Ookla's official client and
  does not submit results to speedtest.net or produce a result URL.
- A speed test transfers a substantial amount of data. On a metered
  connection, use a shorter `--duration`.
