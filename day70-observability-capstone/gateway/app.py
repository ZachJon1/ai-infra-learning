import asyncio
import json
import os
import time
import uuid

from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    generate_latest,
    CONTENT_TYPE_LATEST,
)

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import (
    TraceContextTextMapPropagator,
)


# -------------&-------------------------------------
# 1. Application configuration
# ----------------*----------------------------------

SERVICE_NAME = "day70-inference-gateway"

BACKEND_URL = os.getenv(
    "BACKEND_URL",
    "http://llm-inference:8000",
)

OTLP_ENDPOINT = os.getenv(
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    "http://telemetry-collector:4318/v1/traces",
)

UPSTREAM_TIMEOUT = float(
    os.getenv("UPSTREAM_TIMEOUT_SECONDS", "60")
)


# --------@------------------------------------------
# 2. Prometheus metrics
# ----------------------%enc----------------------------

REQUESTS = Counter(
    "gateway_inference_requests_total",
    "Inference requests completed by the gateway",
    ["status"],
)

LATENCY_BUCKETS = (
    0.005, 0.01, 0.025, 0.05,
    0.1, 0.25, 0.5, 1,
    2, 3, 5, 10, 20, 30, 60, 90,
)

REQUEST_DURATION = Histogram(
    "gateway_inference_duration_seconds",
    "Inference request processing duration",
    buckets=LATENCY_BUCKETS,
)

INFLIGHT = Gauge(
    "gateway_inference_inflight_requests",
    "Inference requests currently being processed",
)

UPSTREAM_DURATION = Histogram(
    "gateway_upstream_duration_seconds",
    "Duration of upstream inference attempts",
    buckets=LATENCY_BUCKETS,
)

SLO_DURATION = Histogram(
    "gateway_inference_slo_duration_seconds",
    "Inference request duration classified by SLO outcome",
    ["outcome"],
    buckets=LATENCY_BUCKETS,
)

for outcome in ("success", "failure", "excluded"):
    SLO_DURATION.labels(outcome=outcome)


# ---------------------------------------------
# 3. OpenTelemetry tracing
# --------------------------------------------------

provider = TracerProvider(
    resource=Resource.create({
        "service.name": SERVICE_NAME,
        "service.version": "0.2.1",
    })
)

exporter = OTLPSpanExporter(
    endpoint=OTLP_ENDPOINT,
    timeout=5,
)

provider.add_span_processor(
    BatchSpanProcessor(
        exporter,
        schedule_delay_millis=1000,
    )
)

trace.set_tracer_provider(provider)

tracer = trace.get_tracer(__name__)

propagator = TraceContextTextMapPropagator()


# --------------------------------------------------
# 4. Application lifecycle
# --------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):

    async with httpx.AsyncClient(
        base_url=BACKEND_URL,
        timeout=httpx.Timeout(
            UPSTREAM_TIMEOUT,
            connect=5.0,
        ),
        limits=httpx.Limits(
            max_connections=32,
            max_keepalive_connections=16,
        ),
        trust_env=False,
    ) as client:

        app.state.client = client

        try:
            yield
        finally:
            provider.shutdown()


app = FastAPI(lifespan=lifespan)


# --------------------------------------------------
# 5. Structured logging
# --------------------------------------------------

def emit_log(level, event, **fields):

    record = {
        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),

        "level": level,
        "service": SERVICE_NAME,
        "event": event,

        **fields,
    }

    print(json.dumps(record), flush=True)


# --------------------------------------------------
# 6. Health and metrics endpoints
# --------------------------------------------------

@app.get("/health")
async def health():

    return {
        "status": "ok",
        "service": SERVICE_NAME,
    }


@app.get("/metrics")
def metrics():

    return Response(
        content=generate_latest(),
        headers={
            "Content-Type": CONTENT_TYPE_LATEST
        },
    )


# --------------------------------------------------
# 7. Basic request validation
# --------------------------------------------------

def validate_payload(payload):

    if not isinstance(payload, dict):
        return "Request must be a JSON object"

    if not isinstance(payload.get("model"), str):
        return "A model name is required"

    messages = payload.get("messages")

    if not isinstance(messages, list) or not messages:
        return "A non-empty messages list is required"

    if payload.get("stream", False) is not False:
        return "Streaming is not supported by this gateway"

    return None


# --------------------------------------------------
# 8. Upstream inference call
# --------------------------------------------------

async def call_backend(client, payload):

    start = time.perf_counter()

    with tracer.start_as_current_span(
        "vllm.inference",
        kind=SpanKind.CLIENT,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:

        span.set_attribute(
            "http.request.method", "POST"
        )

        span.set_attribute(
            "server.address", "llm-inference"
        )

        span.set_attribute("server.port", 8000)

        headers = {}

        # Propagate the current client span context.
        propagator.inject(headers)

        try:

            # Wall-clock timeout for the upstream operation.
            async with asyncio.timeout(UPSTREAM_TIMEOUT):

                upstream = await client.post(
                    "/v1/chat/completions",
                    json=payload,
                    headers=headers,
                )

            status = upstream.status_code

            span.set_attribute(
                "http.response.status_code",
                status,
            )

            if status >= 400:
                span.set_status(
                    Status(StatusCode.ERROR)
                )

            return Response(
                content=upstream.content,
                status_code=status,
                media_type=upstream.headers.get(
                    "content-type",
                    "application/json",
                ),
            )

        except (TimeoutError, httpx.TimeoutException):

            span.set_attribute(
                "error.type", "upstream_timeout"
            )

            span.set_status(Status(StatusCode.ERROR))

            return JSONResponse(
                status_code=504,
                content={"error": "Upstream timeout"},
            )

        except httpx.RequestError:

            span.set_attribute(
                "error.type", "upstream_connection_error"
            )

            span.set_status(Status(StatusCode.ERROR))

            return JSONResponse(
                status_code=502,
                content={
                    "error": "Upstream connection failure"
                },
            )

        finally:

            UPSTREAM_DURATION.observe(
                time.perf_counter() - start
            )


# --------------------------------------------------
# 9. Instrumented inference endpoint
# --------------------------------------------------

def classify_slo_outcome(status):

    if 200 <= status < 300:
        return "success"

    if status in (429, 499):
        return "failure"

    if 400 <= status < 500:
        return "excluded"

    return "failure"

@app.post("/v1/chat/completions")
async def chat_completions(request: Request):

    request_id = uuid.uuid4().hex

    start = time.perf_counter()

    status = 500
    error_type = None

    INFLIGHT.inc()

    parent_context = propagator.extract(
        request.headers
    )

    with tracer.start_as_current_span(
        "POST /v1/chat/completions",
        context=parent_context,
        kind=SpanKind.SERVER,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:

        span_context = span.get_span_context()

        trace_id = format(
            span_context.trace_id, "032x"
        )

        span_id = format(
            span_context.span_id, "016x"
        )

        span.set_attribute(
            "http.request.method", "POST"
        )

        span.set_attribute(
            "http.route", "/v1/chat/completions"
        )

        span.set_attribute(
            "request.id", request_id
        )

        try:

            with tracer.start_as_current_span(
                "gateway.validate",
                record_exception=False,
                set_status_on_exception=False,
            ) as validation_span:

                try:
                    payload = await request.json()

                    validation_error = (
                        validate_payload(payload)
                    )

                except ValueError:
                    validation_error = "Invalid JSON"

                validation_span.set_attribute(
                    "request.valid",
                    validation_error is None,
                )

            if validation_error:

                response = JSONResponse(
                    status_code=400,
                    content={
                        "error": validation_error
                    },
                )

            else:

                response = await call_backend(
                    request.app.state.client,
                    payload,
                )

            status = response.status_code

        except asyncio.CancelledError:

            # Internal classification only:
            # no HTTP 499 response is sent.
            status = 499
            error_type = "request_cancelled"

            raise

        except Exception as exc:

            error_type = type(exc).__name__

            response = JSONResponse(
                status_code=500,
                content={
                    "error": "Internal gateway error"
                },
            )

            status = 500

        finally:

            elapsed = time.perf_counter() - start

            REQUESTS.labels(
                status=str(status)
            ).inc()

            REQUEST_DURATION.observe(elapsed)

            slo_outcome = classify_slo_outcome(status)

            SLO_DURATION.labels(
                outcome=slo_outcome
            ).observe(elapsed)

            INFLIGHT.dec()

            span.set_attribute(
                "request.duration_ms",
                elapsed * 1000,
            )

            span.set_attribute(
                "slo.outcome",
                slo_outcome,
            )

            if status != 499:
                span.set_attribute(
                    "http.response.status_code",
                    status,
                )

            if status >= 500 or status == 499:
                span.set_status(
                    Status(StatusCode.ERROR)
                )

            if error_type:
                span.set_attribute(
                    "error.type", error_type
                )

            emit_log(
                "ERROR" if status >= 500
                else "WARNING" if status >= 400
                else "INFO",

                "inference_request_completed",

                request_id=request_id,
                trace_id=trace_id,
                span_id=span_id,
                method="POST",
                route="/v1/chat/completions",
                status=status,
                duration_ms=round(elapsed * 1000, 3),
                slo_outcome=slo_outcome,
                error_type=error_type,
            )

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Trace-ID"] = trace_id

        return response
