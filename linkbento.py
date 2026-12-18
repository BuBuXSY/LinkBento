#!/usr/bin/env python3
"""Compare one HTTPS target on a direct path and an explicitly selected proxy."""
import argparse
import ipaddress
import json
import math
import os
import re
import shutil
from statistics import median
import subprocess
import sys
from urllib.parse import urlsplit


def parsed_url(value, proxy=False):
    if not value or any(ch.isspace() or ord(ch) < 33 or ord(ch) > 126 for ch in value) or "\\" in value:
        raise argparse.ArgumentTypeError("use an ASCII URL without whitespace or backslashes")
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise argparse.ArgumentTypeError("invalid URL authority or port") from None
    schemes = {"http", "https", "socks5", "socks5h"} if proxy else {"https"}
    if (
        url.scheme not in schemes or not url.hostname or url.username is not None or url.password is not None
        or url.query or url.fragment or "#" in value or "?" in value
        or (proxy and url.path not in ("", "/")) or (port is not None and not 1 <= port <= 65535)
    ):
        raise argparse.ArgumentTypeError("use an HTTPS target or supported proxy URL without credentials, query, or fragment")
    try:
        ipaddress.ip_address(url.hostname)
    except ValueError:
        if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x, re.I)
                   for x in url.hostname.rstrip(".").split(".")):
            raise argparse.ArgumentTypeError("invalid hostname") from None
    return value


def clean_env():
    blocked = {
        "http_proxy", "https_proxy", "all_proxy", "no_proxy", "curl_home", "curl_ssl_backend",
        "sslkeylogfile",
    }
    return {key: value for key, value in os.environ.items() if key.lower() not in blocked}


def probe(curl, target, proxy, timeout, ca_file):
    args = [
        curl, "-q", "--silent", "--globoff", "--output", os.devnull, "--head", "--proto", "=https",
        "--connect-timeout", str(timeout), "--max-time", str(timeout), "--retry", "0",
        "--noproxy", "", "--proxy", proxy or "", "--write-out", "%{json}",
    ]
    if ca_file:
        args += ["--cacert", os.path.abspath(ca_file)]
    args += ["--url", target]
    kind = "proxy" if proxy else "direct"
    try:
        completed = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout + 2, env=clean_env(), check=False,
        )
    except subprocess.TimeoutExpired:
        return {"path": kind, "ok": False, "error": "probe timed out"}
    if completed.returncode:
        # Only a code: curl errors can include target paths/proxy details.
        return {"path": kind, "ok": False, "curl_exit_code": completed.returncode}
    try:
        row = json.loads(completed.stdout)
        marks = [float(row["time_" + k]) for k in (
            "namelookup", "connect", "appconnect", "pretransfer", "starttransfer", "total"
        )]
        if not all(math.isfinite(x) and x >= 0 for x in marks) or marks != sorted(marks):
            raise ValueError
        dns, tcp, tls, ready, first, total = marks
        status = int(row["http_code"])
        if int(row["ssl_verify_result"]) != 0 or not 100 <= status <= 599:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        return {"path": kind, "ok": False, "error": "invalid timing or HTTPS verification data"}
    return {
        "path": kind, "ok": True, "http_status": status,
        "phase_ms": {
            "first_hop_dns": round(dns * 1000, 3),
            "first_hop_tcp_after_dns": round((tcp - dns) * 1000, 3),
            "tunnel_and_tls_after_tcp": round((tls - tcp) * 1000, 3),
            "request_setup_after_tls": round((ready - tls) * 1000, 3),
            "first_byte_after_setup": round((first - ready) * 1000, 3),
            "total": round(total * 1000, 3),
        },
    }


def benchmark(curl, target, proxy, timeout, ca_file, repeat):
    paths = [("direct", None), ("proxy", proxy)] if proxy else [("direct", None)]
    groups = {name: [] for name, _ in paths}
    samples = []
    for index in range(1, repeat + 1):
        ordered = paths if index % 2 else reversed(paths)
        for name, proxy_url in ordered:
            row = {"round": index, **probe(curl, target, proxy_url, timeout, ca_file)}
            groups[name].append(row)
            samples.append(row)

    summary = {}
    for name, rows in groups.items():
        good = [row["phase_ms"] for row in rows if row["ok"]]
        summary[name] = {
            "samples": len(rows),
            "successes": len(good),
            "failures": len(rows) - len(good),
            "median_phase_ms": {
                phase: round(median(metrics[phase] for metrics in good), 3)
                for phase in good[0]
            } if good else None,
        }
    return {
        "schema_version": 1,
        "method": "HEAD",
        "rounds": repeat,
        "samples": samples,
        "summary": summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=lambda s: parsed_url(s))
    parser.add_argument("--proxy", type=lambda s: parsed_url(s, proxy=True))
    parser.add_argument("--timeout", type=float, default=8)
    parser.add_argument("--ca-file", help="Optional PEM CA bundle for target TLS")
    parser.add_argument("--repeat", type=int, default=1,
                        help="Sample each selected path 1–10 times (default: 1)")
    args = parser.parse_args()
    if not 1 <= args.repeat <= 10:
        parser.error("--repeat must be in 1–10")
    if not 0 < args.timeout <= 60:
        parser.error("timeout must be in (0, 60] seconds")
    curl = shutil.which("curl")
    if not curl:
        print("curl >= 7.70 is required", file=sys.stderr)
        return 2
    try:
        result = benchmark(curl, args.target, args.proxy, args.timeout, args.ca_file, args.repeat)
    except OSError:
        print("could not start local curl", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return int(not all(row["ok"] for row in result["samples"]))


if __name__ == "__main__":
    sys.exit(main())
