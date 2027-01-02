"""Fresh-process CPU latency and resident-memory measurement, no core integration (MIT)."""
import json, os, platform, statistics, sys, time
from pathlib import Path


def measure(checkpoint, dataset, output, iterations=1000):
    import psutil
    process = psutil.Process()
    initial = process.memory_info().rss
    started = time.perf_counter()
    from .context_network import load_checkpoint, encode, infer_logits
    import torch
    import_seconds = time.perf_counter()-started
    torch.set_num_threads(1)
    imported = process.memory_info().rss
    started = time.perf_counter()
    model, saved = load_checkpoint(checkpoint)
    load_seconds = time.perf_counter()-started
    loaded = process.memory_info().rss
    from .context_support import mapping
    metadata=Path(dataset).with_name("dataset-summary.json")
    source_groups=json.loads(metadata.read_text())["groups"] if metadata.exists() else saved["groups"]
    indices=mapping(saved,source_groups)
    rows = []
    with Path(dataset).open() as stream:
        for line in stream:
            row = json.loads(line)
            if row["split"] == "test" and row["group"] in indices:
                rows.append({**row,"group":indices[row["group"]]})
                if len(rows) >= iterations:
                    break
    if not rows:
        raise ValueError("No held-out latency inputs")
    from .context_metrics import decision
    times = []
    with torch.inference_mode():
        for i in range(100+iterations):
            row = rows[i % len(rows)]
            t = time.perf_counter_ns()
            x, g, _ = encode([row], saved["vocabulary"], saved["groups"])
            p = infer_logits(model, x, g).softmax(-1)[0].tolist()[:len(saved["groups"][row["group"]]["characters"])]
            decision(p, saved["groups"][row["group"]], saved["thresholds"][saved["groups"][row["group"]]["id"]])
            elapsed = (time.perf_counter_ns()-t)/1e6
            if i >= 100:
                times.append(elapsed)
    times.sort()
    final_rss = process.memory_info().rss
    try:
        import resource
        resource_peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform != "darwin":
            resource_peak *= 1024
    except ImportError:
        resource_peak = getattr(process.memory_info(), "peak_wset", final_rss)
    peak = max(resource_peak, initial, imported, loaded, final_rss)
    def quantile(p):
        return times[min(len(times)-1, int((len(times)-1)*p))]
    result = {"platform": platform.platform(), "processor": platform.machine(), "python": sys.version,
              "torch": str(torch.__version__), "threads": 1, "device": "cpu", "iterations": iterations,
              "includes": "single-sample token encoding, neural forward, softmax and frozen threshold decision",
              "excludes": "host keyboard events, core search, IPC, multi-platform adapters",
              "latency_ms": {"p50": quantile(.5), "p95": quantile(.95), "p99": quantile(.99),
                             "mean": statistics.mean(times), "max": max(times)},
              "torch_import_seconds": import_seconds, "checkpoint_load_seconds": load_seconds,
              "rss_bytes": {"initial": initial, "after_torch_import": imported, "model_loaded": loaded,
                            "after_inference": final_rss, "peak_process": peak, "os_resource_maxrss": resource_peak},
              "checkpoint_bytes": Path(checkpoint).stat().st_size,
              "parameters": sum(p.numel() for p in model.parameters()),
              "memory_note": "Python/PyTorch process RSS; peak is max of OS high-water value and sampled RSS; not native/mobile deployment memory"}
    Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")


if __name__ == "__main__":
    measure(*sys.argv[1:])
