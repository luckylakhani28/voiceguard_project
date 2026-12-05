"""Command line interface: python -m voiceguard <command>."""

import argparse
import json
import sys
from pathlib import Path

from . import HOME
from .batch import run_batch
from .ingest import iter_file
from .storage import Store

DEFAULT_DB = Path("out") / "voiceguard2.db"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="voiceguard", description="Audit voice agent conversations.")
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="end-to-end run on the sample data")
    demo.add_argument("--out", type=Path, default=Path("out"))
    audit = sub.add_parser("audit", help="audit conversation(s) and print full results")
    audit.add_argument("file", type=Path)
    batch = sub.add_parser("batch", help="audit a JSON/JSONL file into the database")
    batch.add_argument("file", type=Path)
    batch.add_argument("--db", type=Path, default=DEFAULT_DB)
    batch.add_argument("--workers", type=int, default=1)
    gen = sub.add_parser("generate", help="write synthetic conversations as JSONL")
    gen.add_argument("--count", type=int, default=1000)
    gen.add_argument("--seed", type=int, default=7)
    gen.add_argument("--out", type=Path, default=HOME / "data" / "generated" / "synthetic.jsonl")
    ev = sub.add_parser("evaluate", help="precision/recall/F1 on labelled cases vs keyword baseline")
    ev.add_argument("--data", type=Path)
    ev.add_argument("--out", type=Path, default=HOME / "benchmarks" / "evaluation.json")
    ev.add_argument("--thresholds", action="store_true", help="threshold sweep on the validation split")
    bench = sub.add_parser("bench", help="run performance benchmarks")
    bench.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 10_000])
    bench.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 8])
    bench.add_argument("--compare-size", type=int, default=10_000)
    bench.add_argument("--out", type=Path, default=HOME / "benchmarks")
    export = sub.add_parser("export", help="export stored (sanitised) audits as JSONL")
    export.add_argument("--db", type=Path, default=DEFAULT_DB)
    export.add_argument("--out", type=Path, default=Path("out") / "export.jsonl")
    export.add_argument("--decision", choices=["PASS", "REVIEW", "FAIL"])
    serve = sub.add_parser("serve", help="start the REST API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    return parser


def export_audits(store: Store, out: Path, decision: str | None = None) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    offset = written = 0
    with out.open("w", encoding="utf-8") as fh:
        while True:
            _, rows = store.find(decision=decision, limit=500, offset=offset)
            if not rows:
                return written
            fh.writelines(json.dumps(r) + "\n" for r in rows)
            written += len(rows)
            offset += 500


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if getattr(args, "file", None) and not args.file.is_file():
        print(f"error: no such file: {args.file}", file=sys.stderr)
        return 2

    if args.command == "demo":
        from .demo import run_demo
        return 0 if run_demo(args.out) else 1
    if args.command == "audit":
        from .engine import Engine
        engine, worst = Engine(), 0
        for item in iter_file(args.file):
            result = engine.audit(item)
            print(result.model_dump_json(indent=2))
            worst = max(worst, 2 if result.status != "COMPLETED" else 0)
        return worst
    if args.command == "batch":
        counts = run_batch(iter_file(args.file), store=Store(args.db), workers=args.workers)
        print(json.dumps(counts, indent=2))
        return 0
    if args.command == "generate":
        from .generator import generate
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8", newline="\n") as fh:
            for _, _, payload in generate(args.count, seed=args.seed):
                fh.write(json.dumps(payload) + "\n")
        print(f"wrote {args.count} conversations to {args.out}")
        return 0
    if args.command == "evaluate":
        if args.thresholds:
            from .contextual import threshold_report
            print(json.dumps(threshold_report(), indent=2))
            return 0
        from .evaluate import HELDOUT_PATH, evaluate
        report = evaluate(args.data or HELDOUT_PATH)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0
    if args.command == "bench":
        from .bench import run
        run(args.sizes, args.workers, args.compare_size, args.out)
        print(f"results written to {args.out}")
        return 0
    if args.command == "export":
        if not args.db.is_file():
            print(f"error: no database at {args.db}", file=sys.stderr)
            return 2
        print(f"exported {export_audits(Store(args.db), args.out, args.decision)} audits to {args.out}")
        return 0
    import uvicorn
    uvicorn.run("voiceguard.api:app", host=args.host, port=args.port)
    return 0
