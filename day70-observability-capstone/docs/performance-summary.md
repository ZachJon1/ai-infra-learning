# Day 70 — Inference Performance Evaluation

## Experimental Environment

- GPU: NVIDIA RTX 3070 Laptop GPU, 8 GB VRAM
- Inference engine: vLLM v0.10.2
- Model: Qwen/Qwen2.5-0.5B-Instruct
- Maximum scheduled sequences: 16
- Gateway version: 0.2.1
- Workload: closed-loop asynchronous HTTP requests
- Prompt length: 49 tokens per request
- Output length: 64 tokens per request
- Sampling temperature: 0

## Experimental Results

| Concurrency | Completed | Output tokens/s | Mean latency (s) | P95 (s) | Peak sampled GPU temperature |
|---:|---:|---:|---:|---:|---:|
| 1 | 12/12 | 90.72 | 0.705 | 0.757 | 74°C |
| 2 | 24/24 | 150.51 | 0.849 | 0.887 | 75°C |
| 4 | 48/48 | 308.56 | 0.828 | 0.871 | 75°C |
| 8 | 96/96 | 556.45 | 0.916 | 0.983 | 78°C |
| 16 | 192/192 | 999.84 | 1.016 | 1.085 | 79°C |
| 32 | 32/32 | 964.42 | 1.603 | 2.097 | 79°C |
| 4 (extended) | 12/144 | 309.56 | 0.819 | 0.850 | 79°C |

## Key Findings

Concurrency sixteen achieved the highest measured aggregate output throughput of 999.84 tokens/s, representing approximately an 11.02-fold improvement over sequential inference.

The concurrency-thirty-two burst experiment exhibited a bimodal latency distribution, with sixteen requests completing at approximately 1.12 seconds and another sixteen at approximately 2.09 seconds. This behavior is consistent with scheduler queueing associated with the configured sixteen-sequence limit.

The extended concurrency-four experiment was terminated by the application's thermal guard. All twelve submitted requests succeeded, while 132 planned requests were not submitted.

Across the seven performance experiments, 416 requests completed successfully, generating 26,624 output tokens. Every attempted request satisfied the three-second latency threshold.

## Hardware Observations

No additional software power-capping, software thermal slowdown, hardware thermal slowdown, hardware power-braking or sync-boost time was recorded during the monitored concurrency experiments.

The extended workload reached its conservative experimental stopping threshold before additional throttling was recorded.

## Limitations

The experiments are preliminary, single-trial measurements. Repeated prompts may benefit from caching, initial GPU temperatures varied, and the concurrency-thirty-two experiment used a substantially shorter workload.

Direct scheduler telemetry was not verified for the concurrency-thirty-two experiment. The observed latency distribution supports, but does not conclusively establish, the proposed queueing explanation.

The extended workload did not complete. Consequently, sustained throughput and steady-state thermal capacity remain unestablished.

The absence of observed request failures does not statistically establish 99.9% production availability.

## Conclusion

The inference infrastructure demonstrated substantial throughput improvements through concurrent serving. The best measured burst configuration was concurrency sixteen. Increasing concurrency beyond this point produced no observed throughput improvement and substantially increased tail latency.

Future capacity optimization should focus on admission control, scheduler configuration, independent reliability measurement and sustained thermal management.
