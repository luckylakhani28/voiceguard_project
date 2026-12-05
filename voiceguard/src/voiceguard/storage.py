"""SQLite persistence: WAL, parameterised SQL, idempotent inserts and a hash chain.

One short-lived connection per operation, so no connection is ever shared between threads.
The hash chain detects accidental or naive edits only. Anyone with write access can recompute it;
it is not tamper-proof without an external anchor for the latest hash.
"""

import json
import random
import sqlite3
import time
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path

from .ingest import sha256
from .models import AuditResult, Status

SCHEMA = """
CREATE TABLE IF NOT EXISTS audits(
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  idempotency_key TEXT NOT NULL UNIQUE,
  audit_id TEXT NOT NULL UNIQUE,
  call_id TEXT NOT NULL,
  agent_id TEXT,
  origin TEXT NOT NULL DEFAULT 'api',
  risk_level TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  decision TEXT NOT NULL CHECK(decision IN ('PASS','REVIEW','FAIL')),
  status TEXT NOT NULL,
  severity TEXT NOT NULL,
  latency_ms REAL NOT NULL,
  created_at TEXT NOT NULL,
  result_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  record_hash TEXT NOT NULL,
  CHECK(status = 'COMPLETED')
);
CREATE INDEX IF NOT EXISTS ix_audits_call ON audits(call_id);
CREATE INDEX IF NOT EXISTS ix_audits_filter ON audits(decision, severity);
CREATE TABLE IF NOT EXISTS audit_policies(
  seq INTEGER NOT NULL REFERENCES audits(seq), policy_id TEXT NOT NULL, PRIMARY KEY(policy_id, seq));
CREATE INDEX IF NOT EXISTS ix_audit_policies_seq ON audit_policies(seq);
CREATE TABLE IF NOT EXISTS incidents(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL, call_id TEXT, payload_hash TEXT NOT NULL, detail TEXT NOT NULL,
  created_at TEXT NOT NULL, UNIQUE(kind, payload_hash, detail));
CREATE INDEX IF NOT EXISTS ix_audits_agent ON audits(agent_id);
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY AUTOINCREMENT, audit_id TEXT NOT NULL REFERENCES audits(audit_id),
  status TEXT NOT NULL CHECK(status IN ('OPEN','INVESTIGATING','RESOLVED','FALSE_POSITIVE')),
  note TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_reviews_audit ON reviews(audit_id);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

STORED, DUPLICATE, CONFLICT, REJECTED, ERROR = "STORED", "DUPLICATE", "CONFLICT", "REJECTED", "ERROR"


def idempotency_key(result: AuditResult) -> str:
    return sha256(f"{result.call_id}|{result.policy_version}|{result.detector_version}")


class Store:
    def __init__(self, path: str | Path, retries: int = 5):
        self.path = str(path)
        self.retries = retries
        if self.path == ":memory:":
            raise ValueError("use a file path; each operation opens its own connection")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            columns = {r[1] for r in db.execute("PRAGMA table_info(audits)")}
            if columns and "agent_id" not in columns:
                raise ValueError("database was created by VoiceGuard 1.x; choose a new database path")
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=NORMAL")
            yield db
        finally:
            db.close()

    def _write(self, work):
        """Run `work(db)` in one IMMEDIATE transaction, retrying a bounded number of times if locked."""
        for attempt in range(self.retries):
            try:
                with self._connect() as db:
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        value = work(db)
                    except BaseException:
                        db.execute("ROLLBACK")
                        raise
                    db.execute("COMMIT")
                    return value
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) and "busy" not in str(exc) or attempt == self.retries - 1:
                    raise
                time.sleep(0.05 * 2**attempt * (1 + random.random()))

    # -- writes -------------------------------------------------------------------------------
    @staticmethod
    def _incident(db, kind: str, result: AuditResult, detail: str):
        db.execute("INSERT OR IGNORE INTO incidents(kind, call_id, payload_hash, detail, created_at) "
                   "VALUES(?,?,?,?,?)",
                   (kind, result.call_id, result.payload_hash, detail, result.ops.audited_at))

    def _save_one(self, db, result: AuditResult, origin: str = "api") -> str:
        if result.status is Status.REJECTED:
            self._incident(db, "REJECTED", result, json.dumps(result.errors))
            return REJECTED
        if result.status is Status.ERROR:
            # Not an audit: recorded as an incident, so a later successful retry can still be stored.
            self._incident(db, "ERROR", result, json.dumps(result.errors))
            return ERROR
        key = idempotency_key(result)
        row = db.execute("SELECT payload_hash FROM audits WHERE idempotency_key=?", (key,)).fetchone()
        if row:
            if row["payload_hash"] != result.payload_hash:
                self._incident(db, "CONFLICT", result, "same_key_different_payload")
                return CONFLICT
            return DUPLICATE
        last = db.execute("SELECT record_hash FROM audits ORDER BY seq DESC LIMIT 1").fetchone()
        prev = last["record_hash"] if last else "0" * 64
        body = result.model_dump_json()
        seq = db.execute(
            "INSERT INTO audits(idempotency_key, audit_id, call_id, agent_id, origin, risk_level, payload_hash,"
            " decision, status, severity, latency_ms, created_at, result_json, prev_hash, record_hash)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, result.audit_id, result.call_id, result.agent_id, origin, result.risk_level, result.payload_hash, result.decision, result.status,
             result.severity, result.ops.latency_ms, result.ops.audited_at, body, prev, sha256(prev + body)),
        ).lastrowid
        db.executemany("INSERT INTO audit_policies(seq, policy_id) VALUES(?,?)",
                       [(seq, pid) for pid in result.policy_ids])
        return STORED

    def save(self, result: AuditResult, origin: str = "api") -> str:
        return self._write(lambda db: self._save_one(db, result, origin))

    def save_many(self, results: Iterable[AuditResult], origin: str = "api") -> list[str]:
        results = list(results)
        return self._write(lambda db: [self._save_one(db, r, origin) for r in results])

    def add_review(self, audit_id: str, status: str, note: str, at: str) -> bool:
        def work(db):
            if not db.execute("SELECT 1 FROM audits WHERE audit_id=?", (audit_id,)).fetchone():
                return False
            db.execute("INSERT INTO reviews(audit_id, status, note, created_at) VALUES(?,?,?,?)",
                       (audit_id, status, note, at))
            return True
        return self._write(work)

    def reviews(self, audit_id: str) -> list[dict]:
        with self._connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT status, note, created_at FROM reviews WHERE audit_id=? ORDER BY id", (audit_id,))]

    def set_setting(self, key: str, value) -> None:
        self._write(lambda db: db.execute(
            "INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value))))

    def get_setting(self, key: str, default=None):
        with self._connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def incidents(self, limit: int = 100) -> list[dict]:
        with self._connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT kind, call_id, detail, created_at FROM incidents ORDER BY id DESC LIMIT ?", (limit,))]

    # -- reads --------------------------------------------------------------------------------
    def get(self, audit_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT result_json FROM audits WHERE audit_id=?", (audit_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def find(self, *, query: str | None = None, decision: str | None = None, severity: str | None = None,
             policy_id: str | None = None, agent_id: str | None = None, origin: str | None = None,
             flagged: bool = False, limit: int = 50, offset: int = 0) -> tuple[int, list[dict]]:
        where, args = [], []
        if query:
            like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(call_id LIKE ? ESCAPE '\\' OR audit_id = ?)")
            args += [like, query]
        if agent_id:
            where.append("agent_id = ?")
            args.append(agent_id)
        if origin:
            where.append("origin = ?")
            args.append(origin)
        if flagged:
            where.append("decision != 'PASS'")
        if decision:
            where.append("decision = ?")
            args.append(decision)
        if severity:
            where.append("severity = ?")
            args.append(severity)
        if policy_id:
            where.append("seq IN (SELECT seq FROM audit_policies WHERE policy_id = ?)")
            args.append(policy_id)
        clause = f" WHERE {' AND '.join(where)}" if where else ""  # fixed fragments only
        with self._connect() as db:
            total = db.execute(f"SELECT COUNT(*) FROM audits{clause}", args).fetchone()[0]
            rows = db.execute(f"SELECT result_json, origin FROM audits{clause} ORDER BY seq DESC LIMIT ? OFFSET ?",
                              [*args, max(1, min(limit, 500)), max(0, offset)]).fetchall()
        return total, [json.loads(r[0]) | {"origin": r[1]} for r in rows]

    def metrics(self) -> dict:
        with self._connect() as db:
            decisions = dict(db.execute("SELECT decision, COUNT(*) FROM audits GROUP BY decision").fetchall())
            total, avg, critical = db.execute(
                "SELECT COUNT(*), AVG(latency_ms), COALESCE(SUM(severity='CRITICAL'),0) FROM audits").fetchone()
            incidents = dict(db.execute("SELECT kind, COUNT(*) FROM incidents GROUP BY kind").fetchall())
            policies = dict(db.execute(
                "SELECT policy_id, COUNT(*) FROM audit_policies GROUP BY policy_id ORDER BY policy_id").fetchall())
        return {
            "total_audits": total,
            "decisions": {d: decisions.get(d, 0) for d in ("PASS", "REVIEW", "FAIL")},
            "violation_rate": decisions.get("FAIL", 0) / total if total else None,
            "critical": critical,
            "processing_errors": incidents.get("ERROR", 0),
            "rejected_inputs": incidents.get("REJECTED", 0),
            "conflicts": incidents.get("CONFLICT", 0),
            "average_latency_ms": avg,
            "policy_counts": policies,
        }

    def summary(self, include_lab: bool = False) -> dict:
        """Every dashboard figure, computed from stored rows in one read snapshot."""
        where = "" if include_lab else " WHERE origin != 'lab'"
        also = "" if include_lab else " AND a.origin != 'lab'"
        with self._connect() as db:
            db.execute("BEGIN")
            total, passed, review, failed, critical, avg = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(decision='PASS'),0), COALESCE(SUM(decision='REVIEW'),0),"
                " COALESCE(SUM(decision='FAIL'),0), COALESCE(SUM(severity='CRITICAL' AND decision='FAIL'),0), AVG(latency_ms)"
                f" FROM audits{where}").fetchone()
            p95 = None
            if total:
                p95 = db.execute(f"SELECT latency_ms FROM audits{where} ORDER BY latency_ms LIMIT 1 OFFSET ?",
                                 (min(total - 1, int(total * 0.95)),)).fetchone()[0]
            risk = dict(db.execute(f"SELECT risk_level, COUNT(*) FROM audits{where} GROUP BY risk_level").fetchall())
            policies = dict(db.execute(
                "SELECT p.policy_id, COUNT(*) FROM audit_policies p JOIN audits a ON a.seq=p.seq"
                f" WHERE 1=1{also} GROUP BY p.policy_id").fetchall())
            trend = [dict(r) for r in db.execute(
                "SELECT substr(created_at,1,16) AS minute, COUNT(*) AS total, SUM(decision='PASS') AS passed,"
                f" SUM(decision='REVIEW') AS review, SUM(decision='FAIL') AS failed FROM audits{where}"
                " GROUP BY minute ORDER BY minute DESC LIMIT 60")][::-1]
            agents = [dict(r) for r in db.execute(
                "SELECT COALESCE(agent_id,'(unassigned)') AS agent_id, COUNT(*) AS total,"
                " SUM(decision='PASS') AS passed, SUM(decision='REVIEW') AS review, SUM(decision='FAIL') AS failed,"
                " SUM(severity='CRITICAL' AND decision='FAIL') AS critical, AVG(latency_ms) AS avg_latency_ms"
                f" FROM audits{where} GROUP BY 1 ORDER BY 1")]
            incidents = dict(db.execute("SELECT kind, COUNT(*) FROM incidents GROUP BY kind").fetchall())
            blocked = db.execute("SELECT COUNT(*) FROM audits WHERE origin='sandbox'"
                                 " AND call_id LIKE '%:blocked-%'").fetchone()[0]
            db.execute("COMMIT")
        return {"total": total, "blocked_attempts": blocked, "passed": passed, "review": review, "failed": failed,
                "violations": failed, "critical": critical,
                "compliance_pct": round(100 * passed / total, 2) if total else None,
                "avg_latency_ms": avg, "p95_latency_ms": p95, "risk_distribution": risk,
                "policy_counts": policies, "trend": trend, "agents": agents, "incidents": incidents}

    def verify_chain(self) -> bool:
        prev = "0" * 64  # genesis: removing early rows is detected
        with self._connect() as db:
            db.execute('BEGIN')  # a consistent snapshot, including the policy index
            for row in db.execute("SELECT * FROM audits ORDER BY seq"):
                if row["prev_hash"] != prev:
                    return False
                if sha256(row["prev_hash"] + row["result_json"]) != row["record_hash"]:
                    return False
                try:
                    result = AuditResult.model_validate_json(row['result_json'])
                except ValueError:
                    return False
                fields = ('audit_id', 'call_id', 'agent_id', 'risk_level', 'payload_hash', 'decision', 'status', 'severity')
                if any(row[f] != getattr(result, f) for f in fields):
                    return False
                if (row['idempotency_key'] != idempotency_key(result)
                        or row['latency_ms'] != result.ops.latency_ms
                        or row['created_at'] != result.ops.audited_at):
                    return False
                policies = {r[0] for r in db.execute('SELECT policy_id FROM audit_policies WHERE seq=?', (row['seq'],))}
                if policies != set(result.policy_ids):
                    return False
                prev = row["record_hash"]
        return True
