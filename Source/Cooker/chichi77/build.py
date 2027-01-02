#!/usr/bin/env python3
"""Single chichi77 Python model entry. Original code, MIT, Chui-Ping Cheng."""
import sys
sys.dont_write_bytecode = True
import argparse
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from keykey_model.configuration import load_config, merge_config, source_override

ACTIONS = {
    "train-context": "train a random-initialized context model and run isolated evaluations",
    "eval-context": "evaluate a saved context run with frozen thresholds",
    "train-source": "freeze reviewed private corpus into aggregate unigram/bigram TSVs",
    "all": "rebuild, apply rules, check integrity and run native regression",
    "build": "rebuild and check integrity; leave the model explicitly unevaluated",
    "validate": "evaluate an existing isolated DB without modifying it",
    "check": "check configuration, declared inputs, engine and correction coverage",
}


def main(argv=None):
    here = Path(__file__).resolve().parent
    repo = here.parents[2]
    parser = argparse.ArgumentParser(description=__doc__, epilog="\n".join(
        name + ": " + description for name, description in ACTIONS.items()),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=ACTIONS, help="action to perform")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--source-corpus", type=Path, help="private committed OpenData corpus root")
    parser.add_argument("--corpus-revision", help="fixed private corpus commit")
    parser.add_argument("--private-report-root", type=Path, help="fresh report directory inside private corpus")
    parser.add_argument("--context-run", type=Path, help="saved isolated neural run; eval-context only")
    parser.add_argument("--output", type=Path, help="fresh isolated output; otherwise use runtime.output_root")
    parser.add_argument("--source-root", type=Path, help="override registered training/lexical source root, read-only")
    parser.add_argument("--engine", type=Path, help="existing replay binary; requires validation.engine_sha256")
    parser.add_argument("--database", type=Path, help="read-only validate/context input; overrides runtime.candidate_database")
    parser.add_argument("--jobs", type=int, help="override runtime.jobs or context training threads")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    try:
        from keykey_model.pipeline import Context
        args.config = args.config or here / ("config/context-model.json" if args.action in ("train-context", "eval-context") else "config/pipeline.json")
        config = load_config(args.config)
        if args.action in ("train-context", "eval-context"):
            if args.source_root:
                source_override(config, Path(config.get("runtime", {}).get("source_root", repo)), args.source_root)
            from keykey_model.context_workflow import run
            run(args, config, here)
            return 0
        if args.context_run:
            raise ValueError("--context-run is only valid for eval-context")
        if args.action == "train-source":
            from keykey_model.source_training import run
            run(args, config, here)
            return 0
        if args.source_corpus or args.corpus_revision or args.private_report_root:
            raise ValueError("Private corpus options are only valid for train-source")
        runtime = config.get("runtime", {})
        original_source = Path(runtime.get("source_root", repo))
        source = args.source_root or original_source
        if args.source_root:
            source_override(config, original_source, source)
        engine = args.engine or runtime.get("engine")
        database = args.database or runtime.get("candidate_database")
        if args.database and args.action != "validate":
            raise ValueError("--database is only valid for the validate action")
        if args.action == "validate" and not database:
            raise ValueError("validate requires --database or runtime.candidate_database")
        output = args.output
        if output is None:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            output = Path(runtime.get("output_root", repo / "Installer/local-builds/chichi77")) / (
                stamp + "-" + args.action + "-" + uuid4().hex[:8])
        jobs = args.jobs if args.jobs is not None else runtime.get("jobs", 8)
        context = Context(config, args.config, output, source, engine, jobs,
                          action=args.action, database=database)
        context.run()
    except Exception as error:
        print(f"{args.action.upper()} FAILED: {type(error).__name__}: {error}",
              file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
