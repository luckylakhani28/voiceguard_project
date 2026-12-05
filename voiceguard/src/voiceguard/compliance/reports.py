"""Compliance report export. Contains redacted evidence only."""

import csv
import io
from datetime import UTC, datetime

COLUMNS = ("audit_id", "call_id", "agent_id", "origin", "audited_at", "decision", "severity", "risk_score",
           "policy_ids", "categories", "explanation", "policy_version", "detector_version")


def _cell(value) -> str:
    text = "" if value is None else str(value)
    # Spreadsheet formula injection: neutralise cells that a spreadsheet would execute.
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_row(record: dict) -> dict:
    from ..safety.risk import CATEGORIES

    flat = {**record, "audited_at": record["ops"]["audited_at"],
            "policy_ids": " ".join(record["policy_ids"]),
            "categories": "; ".join(sorted({CATEGORIES[p] for p in record["policy_ids"]}))}
    return {c: flat.get(c) for c in COLUMNS}


def to_csv(records: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows({k: _cell(v) for k, v in to_row(r).items()} for r in records)
    return buffer.getvalue()


def to_report(records: list[dict], total: int, summary: dict) -> dict:
    return {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "notice": "Synthetic data. PASS means no configured violation was detected, not that a call is safe.",
            "matching_records": total, "included_records": len(records), "truncated": total > len(records),
            "summary": summary, "records": records}
