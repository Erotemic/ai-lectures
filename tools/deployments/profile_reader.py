"""Measure catalog, story, and audio requests against a running reader."""

import argparse
import gzip
from http.client import HTTPConnection, HTTPSConnection
import json
import os
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter, sleep
from urllib.parse import quote, urlsplit


def process_usage(pid):
    directory = Path(f"/proc/{pid}")
    fields = (directory / "stat").read_text().rsplit(") ", 1)[1].split()
    status = dict(line.split(":", 1) for line in (directory / "status").read_text().splitlines())
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"), int(status["VmRSS"].split()[0])


def request(connection, path, *, expected=200, **headers):
    start = perf_counter()
    connection.request("GET", path, headers=headers)
    with connection.getresponse() as response:
        body = response.read()
        elapsed = (perf_counter() - start) * 1000
        if response.status != expected:
            raise ValueError(f"{path} returned HTTP {response.status}, expected {expected}")
        return elapsed, response.headers, body


def document(response):
    _, headers, body = response
    return json.loads(gzip.decompress(body) if headers.get("Content-Encoding") == "gzip" else body)


def sample(connection, path, count, **options):
    times = []
    for _ in range(count):
        elapsed, _, body = request(connection, path, **options)
        times.append(elapsed)
    return dict(p50_ms=round(median(times), 2), p95_ms=round(quantiles(times, n=20, method="inclusive")[18], 2),
                body_bytes=len(body))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18701", help="Reader origin")
    parser.add_argument("--lecture-id", required=True, help="Qualified ID with complete published audio")
    parser.add_argument("--catalog-view", choices=("full", "navigation"), default="full")
    parser.add_argument("--requests", type=int, default=32, help="Sample count per endpoint")
    parser.add_argument("--pid", type=int, help="On Linux, measure idle CPU and memory of this server process")
    parser.add_argument("--idle-seconds", type=float, default=30)
    args = parser.parse_args()
    url = urlsplit(args.url)
    if url.scheme not in {"http", "https"} or not url.hostname or url.path not in {"", "/"} or url.query or url.fragment:
        parser.error("--url must be an HTTP(S) origin")
    if args.requests < 2 or args.idle_seconds <= 0:
        parser.error("Use at least two requests and a positive idle interval")

    connect = HTTPSConnection if url.scheme == "https" else HTTPConnection
    connection = connect(url.hostname, url.port, timeout=30)
    catalog = "/api/library/catalog"
    if args.catalog_view == "navigation":
        catalog += "?view=navigation"
    story = "/api/library/lectures/" + quote(args.lecture_id, safe=":")
    compression = {"Accept-Encoding": "gzip"}
    try:
        first = request(connection, catalog, **compression)
        initial = document(first)
        lecture = document(request(connection, story, **compression))
        recording = next((row for row in lecture["recordings"] if row["complete"]), None)
        if recording is None:
            raise ValueError(f"{args.lecture_id} has no complete published recording")
        media = recording["segments"][0]["url"]
        report = dict(
            lectures=len(initial["lectures"]),
            first_catalog_ms=round(first[0], 2),
            catalog=sample(connection, catalog, args.requests, **compression),
            unchanged_catalog=sample(connection, catalog, args.requests, expected=304,
                                     **{"If-None-Match": first[1]["ETag"]}),
            lecture=sample(connection, story, args.requests, **compression),
            audio_range=sample(connection, media, args.requests, expected=206, Range="bytes=0-65535"),
        )
        if cover := (lecture.get("visuals") or {}).get("cover"):
            if "src" in cover:
                report["cover_bytes"] = len(request(connection, cover["src"])[2])
    finally:
        connection.close()
    if args.pid:
        cpu_before, _ = process_usage(args.pid)
        start = perf_counter()
        sleep(args.idle_seconds)
        cpu_after, rss = process_usage(args.pid)
        elapsed = perf_counter() - start
        report["idle"] = dict(seconds=args.idle_seconds, cpu_percent_of_one_core=round(100 * (cpu_after - cpu_before) / elapsed, 2),
                              rss_mib=round(rss / 1024, 1))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
