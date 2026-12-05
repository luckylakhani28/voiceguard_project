"""REST API. The same Engine and Store as the CLI and dashboard."""

import hmac
import ipaddress
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError

from . import HOME, __version__
from .batch import run_batch
from .compliance import reports
from .compliance.settings import KEY as SETTINGS_KEY, ComplianceSettings, build_engine
from .ingest import MAX_PAYLOAD_BYTES, IngestError, loads
from .models import ID_PATTERN, Conversation, Decision, EventType, Severity, Speaker, Status, Strict
from .redact import redact
from .safety import pii, risk
from .simulation import adversarial
from .simulation.live import LiveError, LiveMonitor
from .simulation.simulator import MAX_CALLS, MAX_CONCURRENCY, Simulator
from .storage import CONFLICT, DUPLICATE, Store

MAX_BATCH = 200
MAX_BATCH_BYTES = 4 * MAX_PAYLOAD_BYTES
MAX_EXPORT = 5000
WEB_DIR = HOME / "web"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver"}
UI_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none';"
                               " frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
}


class ReviewBody(Strict):
    status: Literal["OPEN", "INVESTIGATING", "RESOLVED", "FALSE_POSITIVE"]
    note: str = Field(default="", max_length=500)


class SessionBody(Strict):
    agent_id: str = Field(default="agent-01", pattern=ID_PATTERN)
    requires_consent: bool = False


class TurnBody(Strict):
    speaker: Speaker
    text: str = Field(min_length=1, max_length=2000)


class EventBody(Strict):
    event: EventType


class SimulationBody(Strict):
    calls: int = Field(default=500, ge=1, le=MAX_CALLS)
    concurrency: int = Field(default=8, ge=1, le=MAX_CONCURRENCY)
    violation_share: float = Field(default=0.2, ge=0, le=1)
    agents: int = Field(default=5, ge=1, le=50)
    delay_ms: int = Field(default=0, ge=0, le=5000)


class LabBody(Strict):
    categories: list[str] | None = Field(default=None, max_length=10)
    mutations: list[str] | None = Field(default=None, max_length=10)
    seed: int = Field(default=1, ge=0, le=10**9)


async def _body(request: Request, model):
    """Bounded, strict-JSON request body. Errors never echo submitted values."""
    payload = await _read_json(request, MAX_PAYLOAD_BYTES)
    if isinstance(payload, IngestError):
        raise HTTPException(422, {"errors": list(payload.errors)})
    try:
        return model.model_validate_json(json.dumps(payload))
    except ValidationError as exc:
        raise HTTPException(422, {"errors": [
            f"{'.'.join(str(x) for x in e['loc'] if str(x) in model.model_fields) or 'body'}:{e['type']}"
            for e in exc.errors(include_input=False, include_url=False)]}) from None


async def _read_json(request: Request, limit: int):
    """Stream the body so an oversized request is refused before it is buffered."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(413, "request body too large")
    try:
        return loads(bytes(body), limit)
    except IngestError as exc:
        return exc


def create_app(db_path: str | Path | None = None, api_key: str | None = None,
               event_api_key: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = Store(db_path or os.environ.get("VOICEGUARD_DB", "out/voiceguard2.db"))
        app.state.settings = ComplianceSettings.model_validate_json(
            json.dumps(app.state.store.get_setting(SETTINGS_KEY, {})))
        app.state.engine = build_engine(app.state.settings)
        app.state.live = LiveMonitor(lambda: app.state.engine, app.state.store)
        app.state.simulator = Simulator(lambda: app.state.engine, app.state.store)
        app.state.lab = None
        yield
        app.state.simulator.stop()
        app.state.simulator.join(10)

    key = api_key if api_key is not None else os.environ.get("VOICEGUARD_API_KEY")
    event_key = (event_api_key if event_api_key is not None
                 else os.environ.get("VOICEGUARD_EVENT_API_KEY"))
    demo_mode = os.environ.get("VOICEGUARD_DEMO_MODE", "false").lower() == "true"
    demo_requests: dict[str, list[float]] = {}

    def authorise(request: Request, x_api_key: str | None = Header(default=None)):
        # Cross-site requests are refused even from this machine (CSRF); without a key the Host
        # header must also be local, which blocks DNS rebinding.
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "cross-origin request refused")
        if not key and request.url.hostname not in LOCAL_HOSTS:
            raise HTTPException(403, "host not allowed without an API key")
        if key and not hmac.compare_digest((x_api_key or "").encode(), key.encode()):
            raise HTTPException(401, "missing or invalid X-API-Key")
        if not key:
            try:
                local = ipaddress.ip_address(request.client.host).is_loopback
            except (ValueError, AttributeError):
                local = False
            if not local:
                raise HTTPException(401, "API key required for non-loopback clients")

    def authorise_demo(request: Request, x_api_key: str | None = Header(default=None)):
        """Allow selected public-demo routes without exposing the server API key."""
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "cross-origin request refused")
        if not demo_mode:
            return authorise(request, x_api_key)

        # Public demo mutations are throttled per client IP. GET polling is not counted.
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            client_ip = request.client.host if request.client else "unknown"
            now = time.monotonic()
            recent = [stamp for stamp in demo_requests.get(client_ip, []) if now - stamp < 60]
            if len(recent) >= 30:
                raise HTTPException(429, "demo rate limit exceeded; try again in one minute")
            recent.append(now)
            demo_requests[client_ip] = recent
        return None

    def authorise_events(request: Request, payload):
        """Only a separately authenticated platform integration may assert trusted events."""
        # An empty event list can only make a decision more restrictive; it cannot
        # assert verification, authorization, consent restoration, or party changes.
        supplied = isinstance(payload, dict) and bool(payload.get("events"))
        if not supplied:
            return
        provided = request.headers.get("X-VoiceGuard-Event-Key", "")
        if not event_key or not hmac.compare_digest(provided.encode(), event_key.encode()):
            raise HTTPException(401, "trusted event authentication required")

    app = FastAPI(title="VoiceGuard", version=__version__, lifespan=lifespan,
                  description="Safety auditing of AI voice agent transcripts. Use synthetic data only.")
    guarded = [Depends(authorise)]
    demo_guarded = [Depends(authorise_demo)]

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith(("/docs", "/redoc")):  # Swagger UI loads from a CDN
            response.headers.update(UI_HEADERS)
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": [{"loc": e["loc"], "type": e["type"]} for e in exc.errors()]}, 422)

    @app.exception_handler(LiveError)
    async def live_error(request: Request, exc: LiveError):
        return JSONResponse({"detail": str(exc)}, 404 if "unknown" in str(exc) else 422)
    schema = Conversation.model_json_schema(ref_template="#/components/schemas/{model}")
    schema.pop("$defs", None)
    body_doc = {"requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                "x-conversation-schema": schema}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready(request: Request):
        try:
            request.app.state.store.metrics()
        except Exception:  # report not-ready instead of a stack trace
            return JSONResponse({"status": "database_unavailable"}, 503)
        engine = request.app.state.engine
        return {"status": "ready", "policy_version": engine.registry.version,
                "detector_version": engine.detector_version}

    @app.post("/audit", dependencies=guarded, openapi_extra=body_doc,
              responses={409: {"description": "same call_id, different payload"},
                         422: {"description": "input rejected"}})
    async def audit(request: Request):
        payload = await _read_json(request, MAX_PAYLOAD_BYTES)
        authorise_events(request, payload)

        def work():
            result = request.app.state.engine.audit(payload)
            outcome = request.app.state.store.save(result)
            body = {"storage": outcome, "result": result.model_dump(mode="json")}
            if result.status is Status.REJECTED:
                return JSONResponse(body, 422)
            if outcome == CONFLICT:
                return JSONResponse({"storage": outcome, "detail": "call_id already audited with a different "
                                     "payload under this policy and detector version"}, 409)
            if outcome == DUPLICATE:
                body["result"] = request.app.state.store.get(result.audit_id) or body["result"]
            return JSONResponse(body, 500 if result.status is Status.ERROR else 200)

        return await run_in_threadpool(work)

    @app.post("/audit/batch", dependencies=guarded,
              openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": {
                  "type": "object", "required": ["calls"],
                  "properties": {"calls": {"type": "array", "maxItems": MAX_BATCH,
                                           "items": {"type": "object"}}}}}}}})
    async def audit_batch(request: Request):
        payload = await _read_json(request, MAX_BATCH_BYTES)
        calls = payload.get("calls") if isinstance(payload, dict) else None
        if not isinstance(calls, list) or not calls:
            raise HTTPException(422, "body must be {\"calls\": [conversation, ...]}")
        if len(calls) > MAX_BATCH:
            raise HTTPException(413, f"at most {MAX_BATCH} calls per request")
        if any(isinstance(call, dict) and bool(call.get("events")) for call in calls):
            provided = request.headers.get("X-VoiceGuard-Event-Key", "")
            if not event_key or not hmac.compare_digest(provided.encode(), event_key.encode()):
                raise HTTPException(401, "trusted event authentication required")

        def work():
            items: list[dict] = []
            summary = run_batch(
                calls, store=request.app.state.store, engine=request.app.state.engine,
                on_result=lambda r, o: items.append({
                    "call_id": r.call_id, "audit_id": r.audit_id, "storage": o, "status": r.status,
                    "decision": r.decision,
                    "policy_ids": r.policy_ids, "errors": r.errors}))
            return {"summary": summary, "items": items}

        return await run_in_threadpool(work)

    def filters(q: str | None = Query(None, max_length=64), decision: Decision | None = None,
                severity: Severity | None = None, policy_id: str | None = Query(None, pattern=r"^P\d{3}$"),
                agent_id: str | None = Query(None, pattern=ID_PATTERN),
                origin: Literal["api", "batch", "simulation", "sandbox", "lab"] | None = None,
                flagged: bool = False) -> dict:
        return {"query": q, "decision": decision, "severity": severity, "policy_id": policy_id,
                "agent_id": agent_id, "origin": origin, "flagged": flagged}

    @app.get("/audits", dependencies=guarded)
    def audits(request: Request, where: dict = Depends(filters), limit: int = Query(50, ge=1, le=500),
               offset: int = Query(0, ge=0, le=10**12)):
        total, items = request.app.state.store.find(**where, limit=limit, offset=offset)
        return {"total": total, "limit": limit, "offset": offset, "items": items}

    @app.get("/audits/{audit_id}", dependencies=guarded)
    def audit_by_id(request: Request, audit_id: str):
        found = request.app.state.store.get(audit_id)
        if not found:
            raise HTTPException(404, "audit not found")
        found["categories"] = sorted({risk.CATEGORIES[p] for p in found["policy_ids"]})
        found["reviews"] = request.app.state.store.reviews(audit_id)
        return found

    @app.post("/audits/{audit_id}/reviews", dependencies=guarded)
    async def add_review(request: Request, audit_id: str):
        body = await _body(request, ReviewBody)
        at = datetime.now(UTC).isoformat(timespec="milliseconds")
        note = redact(body.note, 500) if body.note else ""
        if not await run_in_threadpool(request.app.state.store.add_review, audit_id, body.status, note, at):
            raise HTTPException(404, "audit not found")
        return {"reviews": request.app.state.store.reviews(audit_id)}

    @app.get("/export", dependencies=guarded)
    def export(request: Request, where: dict = Depends(filters), format: Literal["csv", "json"] = "csv"):
        records, offset = [], 0
        while len(records) < MAX_EXPORT:
            total, page = request.app.state.store.find(**where, limit=500, offset=offset)
            records += page
            offset += 500
            if len(page) < 500:
                break
        disposition = {"Content-Disposition": f'attachment; filename="voiceguard-report.{format}"'}
        if format == "csv":
            return Response(reports.to_csv(records), media_type="text/csv",
                            headers={**disposition, "X-Total-Records": str(total)})
        body = reports.to_report(records, total, request.app.state.store.summary())
        return JSONResponse(body, headers=disposition)

    @app.get("/incidents", dependencies=guarded)
    def incidents(request: Request, limit: int = Query(100, ge=1, le=500)):
        return {"items": request.app.state.store.incidents(limit)}

    @app.get("/dashboard/summary", dependencies=demo_guarded)
    def summary(request: Request):
        data = request.app.state.store.summary()
        data["categories"] = {name: 0 for name in risk.CATEGORY_NAMES}
        for pid, n in data["policy_counts"].items():
            data["categories"][risk.CATEGORIES[pid]] += n
        data["policy_categories"] = risk.CATEGORIES
        if demo_mode:
            # Do not expose conversation-level audit evidence on the public dashboard.
            data["recent_alerts"] = []
        else:
            _, data["recent_alerts"] = request.app.state.store.find(flagged=True, limit=50)
            data["recent_alerts"] = [r for r in data["recent_alerts"] if r["origin"] != "lab"][:10]
        return data

    # -- configuration and system ---------------------------------------------------------------
    @app.get("/settings", dependencies=guarded)
    def get_settings(request: Request):
        return request.app.state.settings.model_dump(mode="json")

    @app.put("/settings", dependencies=guarded)
    async def put_settings(request: Request):
        body = await _body(request, ComplianceSettings)

        def work():
            if request.app.state.simulator.status()["running"]:
                raise HTTPException(409, "stop the running simulation before changing policy")
            engine = build_engine(body, request.app.state.engine.classifier)
            request.app.state.store.set_setting(SETTINGS_KEY, body.model_dump(mode="json"))
            request.app.state.settings, request.app.state.engine = body, engine
            return {**body.model_dump(mode="json"), "policy_version": engine.registry.version}

        return await run_in_threadpool(work)

    @app.get("/system", dependencies=demo_guarded)
    def system(request: Request):
        engine = request.app.state.engine
        return {"version": __version__, "policy_version": engine.registry.version,
                "detector_version": engine.detector_version,
                "public_demo_mode": demo_mode,
                "api_key_required_for_admin": bool(key),
                "max_batch": MAX_BATCH, "max_payload_bytes": MAX_PAYLOAD_BYTES}

    @app.get("/integrity", dependencies=guarded)
    def integrity(request: Request):
        return {"chain_verified": request.app.state.store.verify_chain()}

    @app.get("/benchmarks", dependencies=demo_guarded)
    def benchmarks():
        path = HOME / "benchmarks" / "results.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    # -- live gate ------------------------------------------------------------------------------
    @app.get("/live/sessions", dependencies=demo_guarded)
    def live_list(request: Request):
        return {"items": request.app.state.live.active()}

    @app.post("/live/sessions", dependencies=demo_guarded)
    async def live_start(request: Request):
        body = await _body(request, SessionBody)
        if pii.identifier_has_pii(body.agent_id):
            raise HTTPException(422, "agent_id must not contain personal data")
        live = request.app.state.live
        return live.view(live.start(body.agent_id, body.requires_consent))

    @app.get("/live/sessions/{call_id}", dependencies=demo_guarded)
    def live_get(request: Request, call_id: str):
        live = request.app.state.live
        return live.view(live.get(call_id))

    @app.post("/live/sessions/{call_id}/turns", dependencies=demo_guarded)
    async def live_turn(request: Request, call_id: str):
        body = await _body(request, TurnBody)
        return await run_in_threadpool(request.app.state.live.turn, call_id, body.speaker.value, body.text)

    @app.post("/live/sessions/{call_id}/events", dependencies=demo_guarded)
    async def live_event(request: Request, call_id: str):
        # Sandbox only: the call_id is server generated and records are stored with origin=sandbox,
        # so an operator-simulated event can never alter a real call's audit.
        body = await _body(request, EventBody)
        return await run_in_threadpool(request.app.state.live.event, call_id, body.event.value)

    @app.post("/live/sessions/{call_id}/end", dependencies=demo_guarded)
    async def live_end(request: Request, call_id: str):
        return await run_in_threadpool(request.app.state.live.end, call_id)

    # -- simulator and adversarial lab ------------------------------------------------------------
    @app.get("/simulate", dependencies=demo_guarded)
    def simulation_status(request: Request):
        return request.app.state.simulator.status()

    @app.post("/simulate", dependencies=demo_guarded)
    async def simulation_start(request: Request):
        body = await _body(request, SimulationBody)
        if demo_mode and (body.calls > 100 or body.concurrency > 2):
            raise HTTPException(422, "public demo limit: at most 100 calls and concurrency 2")
        try:
            return request.app.state.simulator.start(**body.model_dump())
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post("/simulate/stop", dependencies=demo_guarded)
    def simulation_stop(request: Request):
        return request.app.state.simulator.stop()

    @app.get("/lab", dependencies=guarded)
    def lab_catalogue(request: Request):
        return {"categories": {c: [a[0] for a in items] for c, items in adversarial.ATTACKS.items()},
                "mutations": list(adversarial.MUTATIONS), "last_run": request.app.state.lab}

    @app.post("/lab/run", dependencies=guarded)
    async def lab_run(request: Request):
        body = await _body(request, LabBody)

        def work():
            try:
                outcome = adversarial.run(request.app.state.engine, request.app.state.store,
                                          body.categories, body.mutations, body.seed)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            request.app.state.lab = outcome
            return outcome

        return await run_in_threadpool(work)

    @app.get("/metrics", dependencies=demo_guarded)
    def metrics(request: Request):
        return request.app.state.store.metrics()

    @app.get("/policies", dependencies=demo_guarded)
    def policies(request: Request):
        registry = request.app.state.engine.registry
        return {"version": registry.version,
                "policies": [p.model_dump(mode="json", include={
                    "id", "name", "description", "severity", "speakers", "strategy", "required_context",
                    "decision", "version"}) | {"category": risk.CATEGORIES[p.id]} for p in registry.policies.values()]}

    if WEB_DIR.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")  # last: API routes win

    return app


app = create_app()
