import argparse
import asyncio
import json
import math
import statistics
import subprocess
import time

from datetime import datetime, timezone
from pathlib import Path

import httpx


MODEL = "Qwen/Qwen2.5-0.5B-Instruct"

URL = "http://127.0.0.1:8088/v1/chat/completions"

PROMPT = (
    "Explain the relationship between GPU memory, "
    "continuous batching, and inference throughput "
    "in large language model serving."
)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def parse_args():
    parser = argparse.ArgumentParser()

    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--requests", type=int, default=12)
    parser.add_argument("--max-tokens", type=int, default=64)

    parser.add_argument("--gpu-index", type=int, default=0)
    parser.add_argument("--start-temp", type=float, default=75)
    parser.add_argument("--stop-temp", type=float, default=80)

    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    if not 1 <= args.concurrency <= args.requests:
        parser.error("Invalid concurrency or request count")

    if args.max_tokens < 1:
        parser.error("max-tokens must be positive")

    if not 0 < args.start_temp < args.stop_temp <= 80:
        parser.error("Invalid experimental temperature limits")

    if Path(args.output).exists():
        parser.error("Output file already exists")

    return args


def percentile(values, p):
    if not values:
        return None

    ordered = sorted(values)

    index = max(
        0,
        math.ceil(p * len(ordered)) - 1,
    )

    return ordered[index]

def read_gpu_temperature(index):
    result = subprocess.run(
        [
            "nvidia-smi",
            "-i", str(index),
            "--query-gpu=temperature.gpu",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=3,
    )

    return float(result.stdout.strip())


async def monitor_gpu(args, stop, samples, reasons):

    while not stop.is_set():

        try:
            temperature = await asyncio.to_thread(
                read_gpu_temperature,
                args.gpu_index,
            )

            samples.append({
                "timestamp": utc_now(),
                "temperature_c": temperature,
            })

            if temperature >= args.stop_temp:

                reasons.append(
                    f"Temperature reached {temperature} C"
                )

                stop.set()
                return

        except Exception as exc:
            reasons.append(
                f"GPU monitoring failed: {type(exc).__name__}"
            )

            stop.set()
            return

        await asyncio.sleep(1)


async def send_request(client, request_id, max_tokens):

    payload = {
        "model": MODEL,
        "messages": [
            {
                "role": "user",
                "content": PROMPT,
            }
        ],
        "max_tokens": max_tokens,
        "temperature": 0,
        "stream": False,
    }

    result = {
        "request": request_id,
        "started_at": utc_now(),
        "status": None,
        "success": False,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "finish_reason": None,
        "gateway_request_id": None,
        "trace_id": None,
        "error": None,
    }

    started = time.perf_counter()

    try:
        async with asyncio.timeout(70):
            response = await client.post(
                URL,
                json=payload,
            )

        result["status"] = response.status_code

        result["gateway_request_id"] = (
            response.headers.get("x-request-id")
        )

        result["trace_id"] = (
            response.headers.get("x-trace-id")
        )

        if response.status_code == 200:

            data = response.json()

            choice = data["choices"][0]
            usage = data["usage"]

            if not isinstance(
                choice["message"]["content"], str
            ):
                raise ValueError("Invalid response content")

            result["prompt_tokens"] = int(
                usage["prompt_tokens"]
            )

            result["completion_tokens"] = int(
                usage["completion_tokens"]
            )

            result["finish_reason"] = choice.get(
                "finish_reason"
            )

            result["success"] = True

        else:
            result["error"] = (
                f"HTTP {response.status_code}"
            )

    except Exception as exc:
        result["error"] = type(exc).__name__

    result["latency_seconds"] = (
        time.perf_counter() - started
    )

    return result

async def run_benchmark(args):

    initial_temp = read_gpu_temperature(
        args.gpu_index
    )

    if initial_temp >= args.start_temp:
        raise SystemExit(
            f"GPU is {initial_temp} C. "
            "Allow it to cool before benchmarking."
        )

    results = []

    samples = [{
        "timestamp": utc_now(),
        "temperature_c": initial_temp,
    }]

    reasons = []
    stop = asyncio.Event()

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(65, connect=5),
        limits=httpx.Limits(
            max_connections=args.concurrency,
            max_keepalive_connections=args.concurrency,
        ),
        trust_env=False,
    ) as client:

        async def worker(worker_id):

            for request_id in range(
                worker_id + 1,
                args.requests + 1,
                args.concurrency,
            ):

                if stop.is_set():
                    break

                result = await send_request(
                    client,
                    request_id,
                    args.max_tokens,
                )

                results.append(result)

                print(
                    f"request={request_id} "
                    f"http={result['status']} "
                    f"latency="
                    f"{result['latency_seconds']:.4f}s "
                    f"tokens={result['completion_tokens']}",
                    flush=True,
                )

                # Conservative screening policy:
                # stop submitting after an unexpected failure.
                if not result["success"]:
                    reasons.append(
                        f"Request {request_id} failed"
                    )
                    stop.set()

        started_at = utc_now()
        started = time.perf_counter()

        monitor = asyncio.create_task(
            monitor_gpu(
                args, stop, samples, reasons
            )
        )

        try:
            await asyncio.gather(*[
                worker(i)
                for i in range(args.concurrency)
            ])

        finally:
            monitor.cancel()

            await asyncio.gather(
                monitor,
                return_exceptions=True,
            )

        duration = time.perf_counter() - started

    try:
        final_temp = read_gpu_temperature(
            args.gpu_index
        )

        samples.append({
            "timestamp": utc_now(),
            "temperature_c": final_temp,
        })

        if final_temp >= args.stop_temp:
            reasons.append(
                f"Final temperature reached {final_temp} C"
            )

    except Exception as exc:
        reasons.append(
            f"Final GPU check failed: {type(exc).__name__}"
        )

    successful = [
        r for r in results
        if r["success"]
    ]

    latencies = [
        r["latency_seconds"]
        for r in successful
    ]

    output_tokens = sum(
        r["completion_tokens"]
        for r in successful
    )

    prompt_tokens = sum(
        r["prompt_tokens"]
        for r in successful
    )

    within_slo = sum(
        r["latency_seconds"] <= 3
        for r in successful
    )

    attempted = len(results)

    summary = {
        "started_at": started_at,
        "finished_at": utc_now(),
        "concurrency": args.concurrency,
        "max_tokens": args.max_tokens,

        "planned_requests": args.requests,
        "attempted_requests": attempted,
        "successful_requests": len(successful),
        "failed_requests": attempted - len(successful),
        "unsubmitted_requests": args.requests - attempted,

        "duration_seconds": duration,

        "success_rate": (
            len(successful) / attempted
            if attempted else None
        ),

        "latency_sli": (
            within_slo / attempted
            if attempted else None
        ),

        "request_throughput": (
            len(successful) / duration
        ),

        "prompt_token_throughput": (
            prompt_tokens / duration
        ),

        "output_token_throughput": (
            output_tokens / duration
        ),

        "mean_latency_seconds": (
            statistics.mean(latencies)
            if latencies else None
        ),

        "p50_latency_seconds": percentile(
            latencies, 0.50
        ),

        "p95_latency_seconds": percentile(
            latencies, 0.95
        ),

        "p99_latency_seconds": percentile(
            latencies, 0.99
        ),

        "maximum_latency_seconds": (
            max(latencies)
            if latencies else None
        ),

        "total_prompt_tokens": prompt_tokens,
        "total_completion_tokens": output_tokens,

        "initial_gpu_temperature": initial_temp,

        "maximum_sampled_gpu_temperature": max(
            s["temperature_c"]
            for s in samples
        ),

        "completed_full_workload": (
            attempted == args.requests
            and not reasons
        ),

        "stop_reasons": reasons,
    }

    report = {
        "configuration": vars(args),
        "model": MODEL,
        "prompt": PROMPT,
        "summary": summary,
        "requests": sorted(
            results,
            key=lambda r: r["request"],
        ),
        "gpu_samples": samples,
    }

    path = Path(args.output)

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open("x") as file:
        json.dump(report, file, indent=2)

    print("\nBENCHMARK SUMMARY")
    print(json.dumps(summary, indent=2))

    print(f"\nResults saved to {path}")

    return 0 if summary["completed_full_workload"] else 1


if __name__ == "__main__":
    raise SystemExit(
        asyncio.run(
            run_benchmark(parse_args())
        )
    )
