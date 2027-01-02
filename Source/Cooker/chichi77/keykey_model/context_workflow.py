"""Single-entry isolated neural experiment; never cooks or installs a database (MIT)."""
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from collections import Counter
import json, math, os, subprocess, sys, tempfile
from .logging import RunLog, digest
from .context_data import family_index
from .context_metrics import classify, simulated, shadow_metrics, wilson_upper


def write(output, name, value):
    (output/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n")


def validate_config(cfg):
    family_index(cfg["groups"])
    if not isinstance(cfg["radius"], int) or not 1 <= cfg["radius"] <= 4:
        raise ValueError("Context radius must fit the existing 9/10-syllable composition window (1..4)")
    for key in ("epochs", "batch_size", "threads", "patience"):
        if not isinstance(cfg["training"][key], int) or cfg["training"][key] < 1:
            raise ValueError("Invalid training option: " + key)
    if cfg["training"]["learning_rate"] <= 0:
        raise ValueError("Invalid learning rate")
    if cfg.get("noise", {}).get("enabled"):
        if not cfg.get("label_rules") or not 0 < cfg["noise"]["mixture"] < 1:
            raise ValueError("Noise training requires label rules and a mixture in (0,1)")
        if not 1 <= cfg["noise"]["workers"] <= 16:
            raise ValueError("noise.workers must be 1..16")
    spec = cfg["probability_calibration"]
    if not spec["prior_scales"] or 0 not in spec["prior_scales"] or any(
            not math.isfinite(v) or not 0<=v<=1 for v in spec["prior_scales"]):
        raise ValueError("Prior scales must include 0 and be finite in [0,1]")
    if not spec["temperatures"] or 1 not in spec["temperatures"] or any(
            not math.isfinite(v) or v<=0 for v in spec["temperatures"]):
        raise ValueError("Temperatures must include 1 and be positive/finite")
    diag=cfg.get("diagnostics",{})
    for option in ("enabled","original_reading_control"):
        if option in diag and not isinstance(diag[option],bool):raise ValueError("Diagnostic options must be boolean")
    if not isinstance(diag.get("review_reasons",[]),list) or any(not isinstance(s,str) for s in diag.get("review_reasons",[])):
        raise ValueError("Diagnostic review reasons must be strings")
    native=cfg.get("native_context",{})
    if native.get("enabled"):
        if native.get("example")!="typing-context" or native.get("features")!=["context-model-experiment"]:
            raise ValueError("Native context requires isolated typing-context and its experimental feature")
        if not isinstance(native.get("workers",8),int) or not 1<=native.get("workers",8)<=16:
            raise ValueError("Native context workers must be 1..16")
    cal = cfg["calibration"]
    if not 0 < cal["assumed_initial_error_rate"] < 1 or not 0 <= cal["maximum_conditional_false_change_rate"] < 1:
        raise ValueError("Invalid calibration rates")
    if cal["minimum_dev_examples"] < 1 or not cal["confidence_grid"] or not cal["margin_grid"]:
        raise ValueError("Empty calibration evidence/grid")
    if any(not 0 <= value <= 1 for name in ("confidence_grid", "margin_grid") for value in cal[name]):
        raise ValueError("Calibration grid outside probability range")


def run(args, config, cooker):
    repo = Path(cooker).parents[2]
    if "context_model" not in config:
        raise ValueError("Context actions require config/context-model.json or an extending config")
    cfg = config["context_model"]
    if args.jobs is not None:
        cfg["training"]["threads"] = args.jobs
    validate_config(cfg)
    if args.private_report_root:
        raise ValueError("--private-report-root is only valid for train-source; context output is local/private")
    if args.source_corpus:
        cfg["source_corpus"] = str(args.source_corpus.resolve(strict=True))
    if args.corpus_revision:
        cfg["corpus_revision"] = args.corpus_revision
    if args.context_run:
        cfg["input_run"] = str(args.context_run.resolve(strict=True))
    if args.action == "train-context" and cfg.get("input_run"):
        raise ValueError("train-context cannot reuse a trained checkpoint")
    if args.action == "eval-context" and not cfg.get("input_run"):
        raise ValueError("eval-context requires --context-run or context_model.input_run")
    base = Path(config.get("runtime", {}).get("output_root", repo/"Installer/local-builds/chichi77"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = (args.output or base/(stamp+"-"+args.action+"-"+uuid4().hex[:8])).resolve()
    allowed = (repo/"Installer/local-builds").resolve()
    if output.exists() or output == allowed or not output.is_relative_to(allowed):
        raise ValueError("Context output must be a fresh directory under Installer/local-builds")
    output.mkdir(parents=True)
    temporary = output/"tmp"
    temporary.mkdir()
    # All Python/library temporary files are isolated. No global torch cache.
    for key in ("TMPDIR", "TMP", "TEMP", "TORCH_HOME", "TORCHINDUCTOR_CACHE_DIR", "TRITON_CACHE_DIR"):
        os.environ[key] = str(temporary)
    tempfile.tempdir = str(temporary)
    log = RunLog(output)
    log.install()
    try:
        log.path("READ", Path(cooker)/"build.py")
        log.path("READ", Path(cooker)/"requirements-context.txt")
        for path in config["_config_files"]:
            log.path("READ", path)
        for path in config["rules"].values():
            log.path("READ", path)
        log.emit("ACTION " + args.action + "; output includes private corpus-derived contexts; do not distribute")
        log.emit("CONFIG " + json.dumps(config, ensure_ascii=False))
        config["_invocation"] = {"action": args.action, "output": str(output),
                                  "engine": str(args.engine) if args.engine else config.get("runtime", {}).get("engine"),
                                  "database": str(args.database) if args.database else config.get("runtime", {}).get("candidate_database"),
                                  "training_threads": cfg["training"]["threads"]}
        write(output, "resolved-config.json", config)
        import torch
        from importlib.metadata import version
        write(output, "environment.json", {"python": sys.version, "executable": sys.executable,
                                            "packages": {name: version(name) for name in ("torch", "numpy", "psutil")}})
        from .context_network import load_checkpoint, probabilities
        torch.set_num_threads(cfg["training"]["threads"])
        if args.action == "train-context" and cfg.get("noise", {}).get("enabled"):
            from .context_experiment import run as run_experiment
            return run_experiment(args, config, cooker, output, log)
        if args.action == "train-context":
            log.stage = "dataset"
            from .context_data import prepare
            rows, data_summary = prepare(config, output, log)
            dataset = output/"dataset.jsonl"
            log.stage = "training"
            from .context_train import train
            model, saved, training = train(rows, cfg, output, log, digest(dataset))
            checkpoint = output/"model.pt"
        else:
            log.stage = "reload"
            previous = Path(cfg["input_run"])
            checkpoint = previous/"model.pt"
            dataset = previous/"dataset.jsonl"
            model, saved = load_checkpoint(checkpoint)
            if saved.get("format") != 1 or saved.get("initialization") != "random; no external pretrained weights":
                raise ValueError("Not a recorded from-scratch context checkpoint")
            if saved["groups"] != cfg["groups"] or saved["radius"] != cfg["radius"]:
                raise ValueError("Evaluation family/window differs from checkpoint")
            if digest(dataset) != saved["dataset_sha256"]:
                raise ValueError("Evaluation dataset no longer matches trained checkpoint")
            rows = [json.loads(line) for line in dataset.read_text().splitlines() if line.strip()]
            data_summary = json.loads((previous/"dataset-summary.json").read_text())
            training = json.loads((previous/"training.json").read_text())
        log.stage = "heldout"
        test = [r for r in rows if r["split"] == "test" and r.get("view", "clean") == "clean"]
        ps = probabilities(model, test, saved["vocabulary"], saved["groups"])
        novel = [(r,p) for r,p in zip(test,ps) if r["novel"]]
        holdout = {"all": classify(test, ps, saved["groups"]),
                   "novel_contexts": classify([r for r,p in novel], [p for r,p in novel], saved["groups"]),
                   "by_reading_evidence": {evidence: classify([r for r,p in zip(test,ps) if r["reading_evidence"] == evidence],
                                                               [p for r,p in zip(test,ps) if r["reading_evidence"] == evidence], saved["groups"])
                                           for evidence in sorted({r["reading_evidence"] for r in test})},
                   "simulated_all": simulated(test, ps, saved["groups"], saved["thresholds"]),
                   "simulated_novel": simulated([r for r,p in novel], [p for r,p in novel], saved["groups"], saved["thresholds"]),
                   "by_source": {source: classify([r for r,p in zip(test,ps) if r["source"] == source],
                                                  [p for r,p in zip(test,ps) if r["source"] == source], saved["groups"])
                                 for source in sorted({r["source"] for r in test})},
                   "note": "clean-reference context classification and hypothetical initial-error scenarios; not measured typing savings"}
        write(output, "holdout.json", holdout)
        log.emit("HELDOUT " + json.dumps({k: v for k,v in holdout["all"].items() if k != "confusion"}, ensure_ascii=False))
        log.stage = "shadow"
        from .context_shadow import regression
        snapshots = regression(config, output, log, args.engine or config.get("runtime", {}).get("engine"),
                               args.database or config.get("runtime", {}).get("candidate_database"))
        shadow = {}
        for label, sample in snapshots.items():
            ps = probabilities(model, sample["samples"], saved["vocabulary"], saved["groups"])
            result = shadow_metrics(sample["samples"], ps, saved["groups"], saved["thresholds"])
            result["false_change_rate_95pct_wilson_upper"] = wilson_upper(result.get("harm", 0), result.get("baseline_correct", 0))
            result.update({k:v for k,v in sample.items() if k != "samples"})
            article_counts = {}
            for article in sample["articles"]:
                subset = [(r,p) for r,p in zip(sample["samples"],ps) if r["article"] == article["id"]]
                metric = shadow_metrics([r for r,p in subset], [p for r,p in subset], saved["groups"], saved["thresholds"])
                article_counts[article["id"]] = {k:v for k,v in metric.items() if k not in ("changes","interpretation","by_group")}
            result["per_article"] = article_counts
            shadow[label] = result
            log.emit("SHADOW " + label + " " + json.dumps({k:v for k,v in result.items() if not isinstance(v,(dict,list))}, ensure_ascii=False))
        write(output, "shadow-results.json", shadow)
        log.stage = "performance"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(cooker)
        command = [sys.executable, "-B", "-m", "keykey_model.context_benchmark", str(checkpoint), str(dataset), str(output/"performance.json")]
        completed = subprocess.run(command, env=environment, capture_output=True, text=True)
        log.path("CREATE", output/"performance-process.log")
        (output/"performance-process.log").write_text(completed.stdout+completed.stderr)
        if completed.returncode:
            raise ValueError("Performance worker failed; see performance-process.log")
        log.path("CREATE", output/"performance.json")
        performance = json.loads((output/"performance.json").read_text())
        log.emit("LATENCY " + json.dumps(performance["latency_ms"]) + "; RSS " + json.dumps(performance["rss_bytes"]))
        summary = {"role": "isolated from-scratch context-model review; optional experimental native core; not adopted",
                   "action": args.action, "checkpoint": str(checkpoint), "checkpoint_sha256": digest(checkpoint),
                   "dataset": str(dataset), "dataset_sha256": digest(dataset), "data": data_summary,
                   "training": {"parameters": training["parameters"], "selected_epoch": training["selected_epoch"],
                                "thresholds": saved["thresholds"], "checkpoint_bytes": checkpoint.stat().st_size},
                   "holdout": holdout, "shadow": {k:{a:b for a,b in v.items() if a not in ("changes","per_article","articles","other_confusions")}
                                                 for k,v in shadow.items()},
                   "performance": performance,
                   "native_engine": json.loads((output/"native-engine.json").read_text()),
                   "shadow_inputs_sha256": digest(output/"shadow-frozen-inputs.json"),
                   "limitations": ["dictionary-inferred readings and source prose are not manually adjudicated gold",
                                   "heldout documents test this model; source DB already used the source corpora",
                                   "known 131 regression is not a new blind holdout",
                                   "independent shadow decisions are not closed-loop typing action deltas",
                                   "Python/PyTorch memory is not native/mobile deployment memory",
                                   "production core paths, installed app, official DB and corpus unchanged"]}
        if cfg.get("native_context",{}).get("enabled"):
            from .context_native import run as native_run
            if "calibration" in training:
                cfg["calibration"].update(training["calibration"]["config"])
            summary["native_context"]=native_run(config,output,log,model,saved,checkpoint,rows,snapshots)
        write(output, "review.json", summary)
        log.finish("complete-isolated-review", {"review": str(output/"review.json"), "model_sha256": digest(checkpoint)})
        return summary
    except BaseException as error:
        if log.active:
            log.finish("failed", {"type": type(error).__name__, "error": str(error)})
        raise
