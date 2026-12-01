import json
from pathlib import Path


OUTPUT_DIR = Path(__file__).resolve().parent / "dashboards"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

PROMETHEUS = {
    "type": "prometheus",
    "uid": "day70-prometheus",
}

LOKI = {
    "type": "loki",
    "uid": "day70-loki",
}

NAMESPACE = "day70-observability"


def panel(
    title,
    queries,
    unit="short",
    description="",
    panel_type="timeseries",
    minimum=None,
    maximum=None,
):

    defaults = {
        "unit": unit,
    }

    if minimum is not None:
        defaults["min"] = minimum

    if maximum is not None:
        defaults["max"] = maximum

    targets = []

    for index, (expression, legend) in enumerate(queries):

        targets.append({
            "refId": chr(65 + index),
            "expr": expression,
            "legendFormat": legend,
            "datasource": PROMETHEUS,
            "range": True,
            "instant": False,
        })

    return {
        "title": title,
        "description": description,
        "type": panel_type,
        "datasource": PROMETHEUS,
        "targets": targets,

        "fieldConfig": {
            "defaults": defaults,
            "overrides": [],
        },

        "options": {
            "legend": {
                "displayMode": "list",
                "placement": "bottom",
                "showLegend": True,
            },
            "tooltip": {
                "mode": "multi",
            },
        },
    }


def logs_panel(title, expression):

    return {
        "title": title,
        "type": "logs",
        "datasource": LOKI,

        "targets": [
            {
                "refId": "A",
                "expr": expression,
                "queryType": "range",
                "datasource": LOKI,
            }
        ],

        "options": {
            "showTime": True,
            "showLabels": False,
            "wrapLogMessage": True,
            "enableLogDetails": True,
            "sortOrder": "Descending",
        },
    }


def rate_sum(metric, selector, window="1m"):

    return (
        f"sum(rate("
        f"{metric}{{{selector}}}[{window}]"
        f"))"
    )


def percentile(metric, quantile, selector, window="5m"):

    return (
        f"histogram_quantile({quantile}, "
        f"sum by (le) ("
        f"rate({metric}_bucket"
        f"{{{selector}}}[{window}])"
        f"))"
    )


def write_dashboard(filename, uid, title, panels):

    y = 0
    x = 0

    for index, item in enumerate(panels):

        width = 24 if item["type"] == "logs" else 12

        if width == 24 and x != 0:
            x = 0
            y += 8

        item["id"] = index + 1

        item["gridPos"] = {
            "x": x,
            "y": y,
            "w": width,
            "h": 8,
        }

        x += width

        if x >= 24:
            x = 0
            y += 8

    dashboard = {
        "id": None,
        "uid": uid,
        "title": title,

        "tags": [
            "day70",
            "ai-infrastructure",
            "observability",
        ],

        "schemaVersion": 39,
        "version": 1,
        "editable": False,

        "timezone": "browser",
        "refresh": "10s",

        "time": {
            "from": "now-30m",
            "to": "now",
        },

        "panels": panels,
    }

    path = OUTPUT_DIR / filename

    path.write_text(
        json.dumps(dashboard, indent=2) + "\n"
    )

    print(f"Created {path.name}: {len(panels)} panels")

G = 'job="gateway"'

REQUEST_METRIC = "gateway_inference_requests_total"

LATENCY_METRIC = "gateway_inference_duration_seconds"

UPSTREAM_METRIC = "gateway_upstream_duration_seconds"

REQUEST_RATE = rate_sum(REQUEST_METRIC, G, "5m")

SERVER_ERROR_RATE = rate_sum(
    REQUEST_METRIC,
    G + ',status=~"5.."',
    "5m",
)

ERROR_PERCENTAGE = (
    f"100 * ({SERVER_ERROR_RATE} or vector(0)) "
    f"/ {REQUEST_RATE}"
)


inference_panels = [

    panel(
        "Request throughput",
        [(rate_sum(REQUEST_METRIC, G), "Requests/sec")],
        unit="reqps",
        description="Completed inference requests per second.",
        minimum=0,
    ),

    panel(
        "HTTP responses by status",
        [(
            'sum by (status) ('
            'rate(gateway_inference_requests_total'
            '{job="gateway"}[1m]))',
            "HTTP {{status}}",
        )],
        unit="reqps",
        minimum=0,
    ),

    panel(
        "Server error percentage",
        [(ERROR_PERCENTAGE, "HTTP 5xx")],
        unit="percent",
        minimum=0,
        maximum=100,
        description=(
            "Percentage of recorded requests returning "
            "HTTP 5xx. This is not yet our formal SLO."
        ),
    ),

    panel(
        "Gateway latency percentiles",
        [
            (percentile(LATENCY_METRIC, 0.50, G), "P50"),
            (percentile(LATENCY_METRIC, 0.95, G), "P95"),
            (percentile(LATENCY_METRIC, 0.99, G), "P99"),
        ],
        unit="s",
        minimum=0,
    ),

    panel(
        "Mean gateway and upstream latency",
        [
            (
                rate_sum(LATENCY_METRIC + "_sum", G, "5m")
                + " / "
                + rate_sum(LATENCY_METRIC + "_count", G, "5m"),
                "Gateway",
            ),
            (
                rate_sum(UPSTREAM_METRIC + "_sum", G, "5m")
                + " / "
                + rate_sum(UPSTREAM_METRIC + "_count", G, "5m"),
                "Upstream",
            ),
        ],
        unit="s",
        minimum=0,
    ),

    panel(
        "Active inference requests",
        [(
            'sum(gateway_inference_inflight_requests'
            '{job="gateway"})',
            "In flight",
        )],
        minimum=0,
    ),

    logs_panel(
        "Structured inference request logs",
        '{namespace="day70-observability",app="gateway"} '
        '|= "inference_request_completed"',
    ),
]


write_dashboard(
    "inference-service.json",
    "day70-inference-service",
    "01 - Inference Service",
    inference_panels,
)

D = 'job="dcgm"'

gpu_panels = [

    panel(
        "GPU compute utilization",
        [(
            f"DCGM_FI_DEV_GPU_UTIL{{{D}}}",
            "GPU {{gpu}}",
        )],
        unit="percent",
        minimum=0,
        maximum=100,
    ),

    panel(
        "Framebuffer memory utilization",
        [(
            f"100 * DCGM_FI_DEV_FB_USED{{{D}}} / ("
            f"DCGM_FI_DEV_FB_USED{{{D}}} + "
            f"DCGM_FI_DEV_FB_FREE{{{D}}})",
            "GPU {{gpu}}",
        )],
        unit="percent",
        minimum=0,
        maximum=100,
        description="Used divided by used plus free framebuffer memory.",
    ),

    panel(
        "GPU framebuffer memory",
        [
            (
                f"DCGM_FI_DEV_FB_USED{{{D}}}",
                "Used GPU {{gpu}}",
            ),
            (
                f"DCGM_FI_DEV_FB_FREE{{{D}}}",
                "Free GPU {{gpu}}",
            ),
        ],
        unit="mbytes",
        minimum=0,
    ),

    panel(
        "GPU temperature",
        [(
            f"DCGM_FI_DEV_GPU_TEMP{{{D}}}",
            "GPU {{gpu}}",
        )],
        unit="celsius",
    ),

    panel(
        "GPU power consumption",
        [(
            f"DCGM_FI_DEV_POWER_USAGE{{{D}}}",
            "GPU {{gpu}}",
        )],
        unit="watt",
        minimum=0,
    ),

    panel(
        "GPU clock frequencies",
        [
            (
                f"DCGM_FI_DEV_SM_CLOCK{{{D}}}",
                "SM clock GPU {{gpu}}",
            ),
            (
                f"DCGM_FI_DEV_MEM_CLOCK{{{D}}}",
                "Memory clock GPU {{gpu}}",
            ),
        ],
        unit="MHz",
        minimum=0,
    ),
]


write_dashboard(
    "gpu-infrastructure.json",
    "day70-gpu-infrastructure",
    "02 - GPU Infrastructure",
    gpu_panels,
)

V = 'job="vllm"'

vllm_panels = [

    panel(
        "Running and waiting requests",
        [
            (
                f"sum(vllm:num_requests_running{{{V}}})",
                "Running",
            ),
            (
                f"sum(vllm:num_requests_waiting{{{V}}})",
                "Waiting",
            ),
        ],
        minimum=0,
    ),

    panel(
        "KV cache utilization",
        [(
            f"100 * vllm:kv_cache_usage_perc{{{V}}}",
            "{{model_name}}",
        )],
        unit="percent",
        minimum=0,
        maximum=100,
    ),

    panel(
        "Prompt and generation token throughput",
        [
            (
                rate_sum("vllm:prompt_tokens_total", V),
                "Prompt tokens/sec",
            ),
            (
                rate_sum("vllm:generation_tokens_total", V),
                "Generated tokens/sec",
            ),
        ],
        unit="suffix: tokens/s",
        minimum=0,
    ),

    panel(
        "Time to first token",
        [
            (
                percentile(
                    "vllm:time_to_first_token_seconds", 0.50, V
                ),
                "P50 TTFT",
            ),
            (
                percentile(
                    "vllm:time_to_first_token_seconds", 0.95, V
                ),
                "P95 TTFT",
            ),
        ],
        unit="s",
        minimum=0,
    ),

    panel(
        "Inter-token latency",
        [
            (
                percentile(
                    "vllm:inter_token_latency_seconds", 0.50, V
                ),
                "P50",
            ),
            (
                percentile(
                    "vllm:inter_token_latency_seconds", 0.95, V
                ),
                "P95",
            ),
        ],
        unit="s",
        minimum=0,
    ),

    panel(
        "vLLM end-to-end request latency",
        [
            (
                percentile(
                    "vllm:e2e_request_latency_seconds", 0.50, V
                ),
                "P50",
            ),
            (
                percentile(
                    "vllm:e2e_request_latency_seconds", 0.95, V
                ),
                "P95",
            ),
            (
                percentile(
                    "vllm:e2e_request_latency_seconds", 0.99, V
                ),
                "P99",
            ),
        ],
        unit="s",
        minimum=0,
    ),

    panel(
        "Request queue duration",
        [(
            percentile(
                "vllm:request_queue_time_seconds", 0.95, V
            ),
            "P95 queue time",
        )],
        unit="s",
        minimum=0,
    ),

    panel(
        "Request preemptions",
        [(
            f"sum(increase("
            f"vllm:num_preemptions_total{{{V}}}[5m]))",
            "Preemptions in 5m",
        )],
        minimum=0,
    ),
]


write_dashboard(
    "vllm-engine.json",
    "day70-vllm-engine",
    "03 - vLLM Inference Engine",
    vllm_panels,
)

K = (
    'job="kubelet-resource",'
    'namespace="day70-observability"'
)

S = (
    'job="kube-state-metrics",'
    'namespace="day70-observability"'
)

kubernetes_panels = [

    panel(
        "CPU consumption by pod",
        [(
            f"sum by (pod) ("
            f"rate(pod_cpu_usage_seconds_total{{{K}}}[1m]))",
            "{{pod}}",
        )],
        unit="suffix: cores",
        minimum=0,
    ),

    panel(
        "Memory working set by pod",
        [(
            f"sum by (pod) ("
            f"pod_memory_working_set_bytes{{{K}}})",
            "{{pod}}",
        )],
        unit="bytes",
        minimum=0,
    ),

    panel(
        "Total capstone memory working set",
        [(
            f"sum(pod_memory_working_set_bytes{{{K}}})",
            "Namespace memory",
        )],
        unit="bytes",
        minimum=0,
    ),

    panel(
        "Pod readiness",
        [(
            f'kube_pod_status_ready{{{S},condition="true"}}',
            "{{pod}}",
        )],
        minimum=0,
        maximum=1,
    ),

    panel(
        "Container restarts",
        [(
            f"kube_pod_container_status_restarts_total{{{S}}}",
            "{{pod}} / {{container}}",
        )],
        minimum=0,
    ),

    panel(
        "Unavailable deployment replicas",
        [(
            f"kube_deployment_spec_replicas{{{S}}} "
            f"- kube_deployment_status_replicas_available{{{S}}}",
            "{{deployment}}",
        )],
        minimum=0,
    ),

    panel(
        "Bound persistent volume claims",
        [(
            f'kube_persistentvolumeclaim_status_phase'
            f'{{{S},phase="Bound"}}',
            "{{persistentvolumeclaim}}",
        )],
        minimum=0,
        maximum=1,
    ),

    panel(
        "Kubelet resource scrape errors",
        [(
            'resource_scrape_error{job="kubelet-resource"}',
            "{{instance}}",
        )],
        minimum=0,
    ),
]


write_dashboard(
    "kubernetes-resources.json",
    "day70-kubernetes-resources",
    "04 - Kubernetes Resources",
    kubernetes_panels,
)

A = 'job="alloy"'
L = 'job="loki"'
O = 'job="otel-collector"'
T = 'job="tempo"'


telemetry_panels = [

    panel(
        "Prometheus scrape target health",
        [("up", "{{job}}")],
        minimum=0,
        maximum=1,
    ),

    panel(
        "Healthy versus discovered targets",
        [
            ("sum(up)", "Healthy"),
            ("count(up)", "Discovered"),
        ],
        minimum=0,
    ),

    panel(
        "Log delivery and ingestion",
        [
            (
                rate_sum("loki_write_sent_entries_total", A),
                "Alloy entries sent/sec",
            ),
            (
                rate_sum("loki_distributor_lines_received_total", L),
                "Loki entries received/sec",
            ),
        ],
        unit="suffix: entries/s",
        minimum=0,
    ),

    panel(
        "Log drops and delivery retries",
        [
            (
                f"sum(increase("
                f"loki_write_dropped_entries_total{{{A}}}[5m]))",
                "Dropped entries",
            ),
            (
                f"sum(increase("
                f"loki_write_batch_retries_total{{{A}}}[5m]))",
                "Batch retries",
            ),
        ],
        minimum=0,
    ),

    panel(
        "Alloy configuration health",
        [(
            f"alloy_config_last_load_successful{{{A}}}",
            "Configuration loaded",
        )],
        minimum=0,
        maximum=1,
    ),

    panel(
        "Trace span throughput",
        [
            (
                rate_sum("otelcol_receiver_accepted_spans_total", O),
                "Collector accepted",
            ),
            (
                rate_sum("otelcol_exporter_sent_spans_total", O),
                "Collector exported",
            ),
            (
                rate_sum("tempo_distributor_spans_received_total", T),
                "Tempo received",
            ),
        ],
        unit="suffix: spans/s",
        minimum=0,
    ),

    panel(
        "Trace pipeline failures",
        [
            (
                f"sum(increase("
                f"otelcol_receiver_refused_spans_total{{{O}}}[5m]))",
                "Receiver refusals",
            ),
            (
                f"sum(increase("
                f"otelcol_exporter_send_failed_spans_total{{{O}}}[5m]))",
                "Failed exports",
            ),
            (
                f"sum(increase("
                f"tempo_discarded_spans_total{{{T}}}[5m]))",
                "Tempo discarded",
            ),
        ],
        minimum=0,
    ),

    panel(
        "Collector export queue utilization",
        [(
            f"100 * otelcol_exporter_queue_size{{{O}}} "
            f"/ otelcol_exporter_queue_capacity{{{O}}}",
            "{{exporter}}",
        )],
        unit="percent",
        minimum=0,
        maximum=100,
    ),

    panel(
        "Tempo live traces",
        [(
            f"sum(tempo_ingester_live_traces{{{T}}})",
            "Live traces",
        )],
        minimum=0,
    ),

    panel(
        "Prometheus scrape duration",
        [("scrape_duration_seconds", "{{job}}")],
        unit="s",
        minimum=0,
    ),
]


write_dashboard(
    "telemetry-pipeline.json",
    "day70-telemetry-pipeline",
    "05 - Observability Pipeline",
    telemetry_panels,
)

print("\nAll Day 70 dashboards generated.")

# Dashboard 06: Service reliability and alerting

reliability_panels = [

    panel(
        "Availability SLI",
        [
            (
                "100 * day70:slo_availability:ratio5m",
                "5-minute SLI",
            ),
            (
                "100 * day70:slo_availability:ratio1h",
                "1-hour SLI",
            ),
            ("vector(99.9)", "SLO target"),
        ],
        unit="percent",
        minimum=0,
        maximum=100,
        description=(
            "Successful eligible requests divided by "
            "all eligible requests."
        ),
    ),

    panel(
        "Latency SLI",
        [
            (
                "100 * day70:slo_latency:ratio5m",
                "5-minute SLI",
            ),
            (
                "100 * day70:slo_latency:ratio1h",
                "1-hour SLI",
            ),
            ("vector(95)", "SLO target"),
        ],
        unit="percent",
        minimum=0,
        maximum=100,
        description=(
            "Eligible requests succeeding within "
            "three seconds."
        ),
    ),

    panel(
        "Availability error budget remaining - 1h",
        [(
            "100 * (1 - "
            "(1 - day70:slo_availability:ratio1h)"
            " / 0.001)",
            "Remaining budget",
        )],
        unit="percent",
        description=(
            "Remaining error budget within the rolling "
            "one-hour laboratory window. Negative values "
            "indicate budget exhaustion."
        ),
    ),

    panel(
        "Latency error budget remaining - 1h",
        [(
            "100 * (1 - "
            "(1 - day70:slo_latency:ratio1h)"
            " / 0.05)",
            "Remaining budget",
        )],
        unit="percent",
        description=(
            "Remaining latency error budget within "
            "the rolling one-hour window."
        ),
    ),

    panel(
        "Availability burn rate",
        [
            (
                "day70:slo_availability:burnrate5m",
                "Availability burn rate",
            ),
            ("vector(1)", "Sustainable rate"),
            ("vector(10)", "Alert threshold"),
        ],
        unit="suffix: x",
        minimum=0,
    ),

    panel(
        "Latency burn rate",
        [
            (
                "day70:slo_latency:burnrate5m",
                "Latency burn rate",
            ),
            ("vector(1)", "Sustainable rate"),
            ("vector(2)", "Alert threshold"),
        ],
        unit="suffix: x",
        minimum=0,
    ),

    panel(
        "Eligible request volume",
        [
            (
                "day70:slo_eligible_requests:increase5m",
                "5-minute volume",
            ),
            (
                "day70:slo_eligible_requests:increase1h",
                "1-hour volume",
            ),
        ],
        minimum=0,
        description="Estimated eligible request counts.",
    ),

    panel(
        "Pending and firing alerts",
        [
            (
                'sum(ALERTS{alertstate="pending"}) '
                'or vector(0)',
                "Pending",
            ),
            (
                'sum(ALERTS{alertstate="firing"}) '
                'or vector(0)',
                "Firing",
            ),
        ],
        minimum=0,
        description=(
            "Prometheus alert instances, including "
            "alerts inhibited by Alertmanager."
        ),
    ),

    panel(
        "Webhook notifications received",
        [(
            'sum by (channel, state) ('
            'increase(day70_alert_notifications_total'
            '{job="notification-receiver"}[5m]))',
            "{{channel}} / {{state}}",
        )],
        minimum=0,
    ),

    panel(
        "Alerting infrastructure health",
        [(
            'up{job=~"prometheus|alertmanager|notification-receiver"}',
            "{{job}}",
        )],
        minimum=0,
        maximum=1,
    ),

    logs_panel(
        "Alert notification history",
        '{namespace="day70-observability",'
        'app="notification-receiver"} '
        '| json '
        '| event="alert_notification_received"',
    ),
]


write_dashboard(
    "service-reliability.json",
    "day70-service-reliability",
    "06 - Service Reliability and Alerting",
    reliability_panels,
)