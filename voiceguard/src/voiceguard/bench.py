"""Reproducible benchmarks. Every number written here is measured in this process on this machine."""

import ctypes
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

from . import HOME
from .batch import run_batch
from .engine import Engine
from .generator import generate
from .ingest import iter_file
from .storage import Store

OUT_DIR = HOME / "benchmarks"
SEED = 2026
CHUNK = 200


def peak_memory_mb() -> float | None:
    """Peak resident set of THIS process since start (worker processes are not included)."""
    try:
        if sys.platform == "win32":
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                    (n, ctypes.c_size_t) for n in ("peak_ws", "ws", "qpp", "qp", "qnpp", "qnp", "pf", "peak_pf")]

            counters = Counters()
            counters.cb = ctypes.sizeof(counters)
            kernel, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
            kernel.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
            if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
                return None
            return round(counters.peak_ws / 2**20, 1)
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(peak / (2**20 if sys.platform == "darwin" else 1024), 1)
    except (OSError, ImportError, AttributeError):
        return None


def total_ram_gb() -> float | None:
    try:
        if sys.platform == "win32":
            kib = ctypes.c_ulonglong()
            ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kib))
            return round(kib.value / 2**20, 1)
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (OSError, AttributeError, ValueError):
        return None


def cpu_name() -> str:
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def environment(engine: Engine) -> dict:
    return {
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "cpu": cpu_name(),
        "logical_cpus": os.cpu_count(),
        "ram_gb": total_ram_gb(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "dependencies": {n: metadata.version(n) for n in ("pydantic", "pydantic-core", "pyyaml", "fastapi")},
        "policy_version": engine.registry.version,
        "detector_version": engine.detector_version,
        "seed": SEED,
        "chunk_size": CHUNK,
    }


def _percentiles(samples: list[float]) -> dict:
    q = statistics.quantiles(samples, n=100, method="inclusive")
    return {"p50_ms": round(q[49], 3), "p95_ms": round(q[94], 3), "p99_ms": round(q[98], 3),
            "max_ms": round(max(samples), 3)}


def bench_engine(engine: Engine, count: int) -> dict:
    """Pure audit engine: validation + detection + temporal checks. Generation time is excluded."""
    latencies, errors, decisions = [], 0, {"PASS": 0, "REVIEW": 0, "FAIL": 0}
    violations: Counter = Counter()
    for _, _, payload in generate(count, seed=SEED):
        start = time.perf_counter()
        result = engine.audit(payload)
        latencies.append((time.perf_counter() - start) * 1000)
        decisions[result.decision.value] += 1
        violations.update(result.policy_ids)
        errors += result.status != "COMPLETED"
    busy = sum(latencies) / 1000
    return {"calls": count, "audit_seconds": round(busy, 3), "calls_per_second": round(count / busy, 1),
            "avg_ms": round(statistics.fmean(latencies), 3), **_percentiles(latencies), "errors": errors,
            "error_rate": errors / count, "decisions": decisions,
            "conversations_by_policy": dict(sorted(violations.items())),
            "peak_memory_mb_so_far": peak_memory_mb()}


def write_workload(path: Path, count: int) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for _, _, payload in generate(count, seed=SEED):
            fh.write(json.dumps(payload) + "\n")


def bench_pipeline(source: Path, count: int, workdir: Path, workers: int, persist: bool = True,
                   name: str = "") -> dict:
    """Streaming JSONL read + audit + (optionally) SQLite persistence, wall clock incl. worker start-up."""
    db = workdir / f"{name or f'p{count}-{workers}-{persist}'}.db"
    store = Store(db) if persist else None
    start = time.perf_counter()
    counts = run_batch(iter_file(source), store=store, workers=workers, chunk_size=CHUNK)
    seconds = time.perf_counter() - start
    row = {"calls": count, "workers": workers, "persisted": persist, "seconds": round(seconds, 3),
           "calls_per_second": round(count / seconds, 1), "errors": counts.get("status_ERROR", 0),
           "rejected": counts.get("status_REJECTED", 0)}
    if store:
        row["db_mb"] = round(sum(p.stat().st_size for p in workdir.glob(db.name + "*")) / 2**20, 2)
        row["chain_verified"] = store.verify_chain()
    return row


def run(sizes: list[int], worker_counts: list[int], compare_size: int = 10_000,
        out_dir: Path = OUT_DIR, log=print) -> dict:
    engine = Engine()
    report: dict = {"environment": environment(engine), "engine": [], "pipeline": [], "workers": [],
                    "persistence": [], "duplicates": None}
    out_dir.mkdir(parents=True, exist_ok=True)

    def save():
        (out_dir / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out_dir / "REPORT.md").write_text(render(report), encoding="utf-8")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        workdir = Path(tmp)
        for size in sorted(sizes):
            row = bench_engine(engine, size)
            report["engine"].append(row)
            log(f"engine   {size:>9,} calls: {row['calls_per_second']:>8} calls/s  p99 {row['p99_ms']} ms")
            save()
            source = workdir / f"w{size}.jsonl"
            write_workload(source, size)
            row = bench_pipeline(source, size, workdir, workers=1)
            report["pipeline"].append(row)
            log(f"pipeline {size:>9,} calls: {row['calls_per_second']:>8} calls/s  {row['seconds']} s")
            save()

        source = workdir / f"cmp{compare_size}.jsonl"
        write_workload(source, compare_size)
        for workers in worker_counts:
            row = bench_pipeline(source, compare_size, workdir, workers, name=f"workers{workers}")
            report["workers"].append(row)
            log(f"workers={workers}: {row['calls_per_second']} calls/s")
        for persist in (False, True):
            report["persistence"].append(
                bench_pipeline(source, compare_size, workdir, 1, persist, name=f"persist{persist}"))
        # Resubmit the same file to an already populated database: everything must be a duplicate.
        store = Store(workdir / "persistTrue.db")
        before = store.metrics()["total_audits"]
        start = time.perf_counter()
        counts = run_batch(iter_file(source), store=store, chunk_size=CHUNK)
        report["duplicates"] = {
            "resubmitted": compare_size, "seconds": round(time.perf_counter() - start, 3),
            "detected_duplicates": counts.get("outcome_DUPLICATE", 0),
            "new_records": store.metrics()["total_audits"] - before}
        save()
    return report


def _table(rows: list[dict], columns: list[str]) -> str:
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(str(r.get(c, "")) for c in columns) + " |" for r in rows]
    return "\n".join(lines)


def render(report: dict) -> str:
    env = report["environment"]
    parts = [
        "# VoiceGuard benchmark report",
        "Generated by `python -m voiceguard bench`. All values are measured; nothing is extrapolated.",
        "Workload: seeded synthetic templates (about 20% risky scenarios). Real transcripts will differ.",
        "## Environment",
        "\n".join(f"- {k}: {v}" for k, v in env.items()),
        "## Audit engine only (single process)",
        _table(report["engine"], ["calls", "audit_seconds", "calls_per_second", "avg_ms", "p50_ms", "p95_ms", "p99_ms",
                                  "errors", "error_rate", "peak_memory_mb_so_far"]),
        "## Violation detection counts (conversations per policy, and decisions)",
        "\n".join(f"- {r['calls']:,} calls: decisions {r['decisions']}; policies {r['conversations_by_policy']}"
                  for r in report["engine"]),
        "## Full pipeline: JSONL ingest + audit + SQLite",
        _table(report["pipeline"], ["calls", "workers", "seconds", "calls_per_second", "errors", "db_mb",
                                    "chain_verified"]),
        "## Worker processes",
        _table(report["workers"], ["calls", "workers", "seconds", "calls_per_second"]),
        "## Persistence overhead",
        _table(report["persistence"], ["calls", "persisted", "seconds", "calls_per_second"]),
        "## Duplicate resubmission",
        f"{report['duplicates']}",
    ]
    return "\n\n".join(parts) + "\n"
