"""Concurrent request tester using only the Python standard library."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen


def percentile(samples, pct):
    if not samples:
        return None
    ordered = sorted(samples)
    index = max(0, min(len(ordered) - 1, math.ceil(pct / 100 * len(ordered)) - 1))
    return round(ordered[index], 4)


def run_one(url, timeout):
    start = time.perf_counter()
    try:
        with urlopen(url, timeout=timeout) as response:
            status = response.status
            payload = json.load(response)
            return {"status": status, "backend": payload.get("backend", "unknown"),
                    "elapsed_seconds": time.perf_counter() - start}
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        return {"status": "error", "backend": "error", "error": str(exc),
                "elapsed_seconds": time.perf_counter() - start}


def main():
    ap = argparse.ArgumentParser(description="Compare load-balancing algorithms locally")
    ap.add_argument("--port", type=int, choices=(8080, 8081), required=True,
                    help="8080=round robin, 8081=least connections")
    ap.add_argument("--requests", type=int, default=30)
    ap.add_argument("--concurrency", type=int, default=9)
    ap.add_argument("--delay", type=float, default=0.5, help="base delay per simulated request")
    ap.add_argument("--output", type=str, help="optional JSON output file")
    args = ap.parse_args()
    if args.requests < 1 or args.concurrency < 1 or not 0 <= args.delay <= 10:
        ap.error("requests/concurrency must be positive, and delay must be 0..10")
    url = f"http://127.0.0.1:{args.port}/infer?{urlencode({'delay': args.delay})}"
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [pool.submit(run_one, url, max(10, args.delay * 3 + 10)) for _ in range(args.requests)]
        results = [future.result() for future in as_completed(futures)]
    wall_seconds = time.perf_counter() - started
    latencies = [x["elapsed_seconds"] for x in results if x["status"] == 200]
    summary = {
        "algorithm": "round-robin" if args.port == 8080 else "least-connections",
        "requests": args.requests,
        "concurrency": args.concurrency,
        "base_delay_seconds": args.delay,
        "backend_counts": dict(sorted(Counter(x["backend"] for x in results).items())),
        "success_count": sum(x["status"] == 200 for x in results),
        "error_count": sum(x["status"] != 200 for x in results),
        "elapsed_wall_seconds": round(wall_seconds, 4),
        "throughput_requests_per_second": round(len(results) / wall_seconds, 3),
        "p50_success_latency_seconds": percentile(latencies, 50),
        "p95_success_latency_seconds": percentile(latencies, 95),
    }
    print(json.dumps(summary, indent=2))
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)
            fh.write("\n")


if __name__ == "__main__":
    main()
