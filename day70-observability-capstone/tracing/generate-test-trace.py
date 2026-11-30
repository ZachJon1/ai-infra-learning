import json
import secrets
import time
from pathlib import Path
from urllib.request import Request, urlopen


ENDPOINT = "http://127.0.0.1:4318/v1/traces"

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
RESULTS.mkdir(exist_ok=True)

trace_id = secrets.token_hex(16)
root_span_id = secrets.token_hex(8)

start = time.time_ns() - 500_000_000


def make_span(name, start_ms, end_ms, parent=None,
              span_id=None, kind=1):

    span = {
        "traceId": trace_id,
        "spanId": span_id or secrets.token_hex(8),
        "name": name,
        "kind": kind,

        "startTimeUnixNano": str(
            start + start_ms * 1_000_000
        ),

        "endTimeUnixNano": str(
            start + end_ms * 1_000_000
        ),

        "attributes": [
            {
                "key": "day70.synthetic",
                "value": {"boolValue": True}
            }
        ],

        "status": {"code": 1}
    }

    if parent:
        span["parentSpanId"] = parent

    return span


def resource_spans(service_name, spans):
    return {
        "resource": {
            "attributes": [
                {
                    "key": "service.name",
                    "value": {"stringValue": service_name}
                }
            ]
        },
        "scopeSpans": [
            {
                "scope": {"name": "day70-trace-test"},
                "spans": spans
            }
        ]
    }


root_span = make_span(
    "gateway.request",
    0,
    500,
    span_id=root_span_id,
    kind=2
)

validation_span = make_span(
    "gateway.validate",
    10,
    40,
    parent=root_span_id
)

inference_span = make_span(
    "backend.inference",
    50,
    450,
    parent=root_span_id,
    kind=2
)

payload = {
    "resourceSpans": [
        resource_spans(
            "day70-test-gateway",
            [root_span, validation_span]
        ),
        resource_spans(
            "day70-test-backend",
            [inference_span]
        )
    ]
}

request = Request(
    ENDPOINT,
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST"
)

with urlopen(request, timeout=10) as response:
    body = response.read().decode("utf-8")

    print("HTTP status:", response.status)
    print("Response:", body)

    result = json.loads(body or "{}")
    partial = result.get("partialSuccess", {})

    if int(partial.get("rejectedSpans", 0)) > 0:
        raise RuntimeError(
            f"Collector rejected spans: {partial}"
        )

(RESULTS / "test-trace-id.txt").write_text(
    trace_id + "\n"
)

(RESULTS / "test-trace-payload.json").write_text(
    json.dumps(payload, indent=2)
)

print("Trace ID:", trace_id)
print("Root span ID:", root_span_id)
print("Generated spans: 3")
