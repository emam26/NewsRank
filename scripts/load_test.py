from __future__ import annotations

import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def request_once(url: str) -> tuple[float, bool]:
    start = time.perf_counter()
    try:
        with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=10) as response:
            ok = 200 <= response.status < 300
            response.read()
    except (URLError, TimeoutError, OSError):
        ok = False
    return (time.perf_counter() - start) * 1000, ok


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(fraction * (len(ordered) - 1)))], 2)


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the local NewsRank feed API using concurrent GET requests.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--profile", default="technology")
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()
    url = f"{args.base_url.rstrip('/')}/api/feed?profile_id={args.profile}&tab=for-you&limit=10"
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(lambda _: request_once(url), range(args.requests)))
    elapsed = time.perf_counter() - started
    times = [item[0] for item in results]
    successes = sum(item[1] for item in results)
    report = {
        "endpoint": url,
        "requests": args.requests,
        "concurrency": args.concurrency,
        "duration_seconds": round(elapsed, 3),
        "request_rate_per_second": round(args.requests / elapsed, 2) if elapsed else None,
        "p50_latency_ms": percentile(times, 0.50),
        "p95_latency_ms": percentile(times, 0.95),
        "error_rate": round((args.requests - successes) / args.requests, 4) if args.requests else 0,
        "successes": successes,
        "measurement": "local client-side requests; single run, not a production capacity claim",
    }
    output = ROOT / "data" / "results" / "load_test.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if successes != args.requests:
        raise SystemExit("Some requests failed; see the JSON error rate and API logs.")


if __name__ == "__main__":
    main()
