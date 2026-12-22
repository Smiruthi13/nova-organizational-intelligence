"""FastAPI application: JSON API under /api and the static web UI at /.

Production hardening (NOVA_ENV=production):
* PostgreSQL required (never the container's temporary disk)
* admin token for destructive / configuration / credit-spending admin endpoints
* per-IP rate limits for AI calls and uploads, plus a daily AI credit cap
* security headers, generic error responses, API docs disabled
* local LLMs (Ollama) disabled
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import mimetypes
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import answer, conflicts, discovery, evaluation, insights
from .config import PROVIDERS, ROOT, provider_default_model, settings
from .core import PERSONAS, Nova
from .llm import BudgetExceeded, LLMUnavailable
from .retrieval import Scope, search_chunks, search_memories
from .seed import seed
from .storage import StorageError
from .text import SUPPORTED_EXTENSIONS, parse_file

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # never log provider URLs per request
log = logging.getLogger("nova.app")

FRONTEND = ROOT / "frontend"


def _frontend_build() -> str:
    """Content hash of the UI files: changes on every deploy that touches the frontend."""
    digest = hashlib.sha256()
    for name in ("index.html", "app.js", "styles.css"):
        f = FRONTEND / name
        if f.exists():
            digest.update(f.read_bytes())
    return digest.hexdigest()[:12]


FRONTEND_BUILD = _frontend_build()


def _index_html() -> str:
    """index.html with cache-busted asset URLs and the build id the script compares with the API's."""
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    for asset in ("/static/app.js", "/static/styles.css"):
        html = html.replace(f'"{asset}"', f'"{asset}?v={FRONTEND_BUILD}"')
    return html.replace("<head>", f'<head>\n  <meta name="nova-build" content="{FRONTEND_BUILD}">', 1)
GOLDEN = ROOT / "sample_data" / "eval.json"
RUNTIME_KEYS = ("llm_provider", "llm_model", "llm_extraction", "credit_budget", "daily_credit_cap")

_state: dict = {"seeding": False, "started": time.time()}
_ingest_lock = threading.Lock()


class ConfigError(RuntimeError):
    pass


def check_production_config() -> None:
    if not settings.production:
        return
    if not settings.database_url and os.environ.get("NOVA_ALLOW_EPHEMERAL") != "1":
        raise ConfigError("NOVA_ENV=production requires DATABASE_URL (PostgreSQL). Refusing to store data on a temporary disk.")
    if not settings.admin_token:
        log.warning("NOVA_ADMIN_TOKEN is not set: admin endpoints are disabled")


def get_nova() -> Nova:
    if "nova" not in _state:
        _state["nova"] = Nova(settings)
        _apply_runtime_settings(_state["nova"])
    return _state["nova"]


def _apply_runtime_settings(nova: Nova) -> None:
    saved = nova.db.kv_get("runtime_settings", {}) or {}
    for k, v in saved.items():
        if k in RUNTIME_KEYS:
            setattr(nova.settings, k, v)
    if not nova.settings.provider_allowed(nova.settings.llm_provider):
        nova.settings.llm_provider = "none"


def _autoseed(nova: Nova) -> None:
    if nova.db.scalar("SELECT COUNT(*) FROM sources"):
        return
    _state["seeding"] = True
    try:
        with _ingest_lock:
            if not nova.db.scalar("SELECT COUNT(*) FROM sources"):
                n = len(seed(nova, use_llm=False))
                log.info("Auto-seeded sample organisation (%s documents)", n)
    except Exception:  # noqa: BLE001 - never take the server down because of the demo seed
        log.exception("Auto-seed failed")
    finally:
        _state["seeding"] = False


@asynccontextmanager
async def lifespan(_app: FastAPI):
    check_production_config()
    nova = get_nova()  # load embedder, open DB and run migrations before serving
    if settings.autoseed:
        threading.Thread(target=_autoseed, args=(nova,), daemon=True).start()
    yield


app = FastAPI(title="NOVA Organizational Memory", version="1.1.0", lifespan=lifespan,
              docs_url="/api/docs" if settings.enable_docs else None, redoc_url=None,
              openapi_url="/api/openapi.json" if settings.enable_docs else None)


# ------------------------------------------------------------------ middleware & errors
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "no-referrer")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    h.setdefault("Content-Security-Policy", CSP)
    if settings.production:
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    path = request.url.path
    if path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
        h["X-Nova-Build"] = FRONTEND_BUILD  # lets an open tab notice that the server was redeployed
    elif path.startswith("/static/"):
        # versioned URLs (?v=<build>) never change; anything else must be revalidated
        h["Cache-Control"] = "public, max-age=31536000, immutable" if request.query_params.get("v") == FRONTEND_BUILD else "no-cache"
    return response


# AI failures: administrators see the real reason (budget, provider error); everyone
# else gets a neutral message without credits, providers or model details.
@app.exception_handler(BudgetExceeded)
async def _budget(req: Request, exc):
    log.info("AI limit reached: %s", exc)
    detail = str(exc) if is_admin(req.headers.get("x-nova-admin", "")) else \
        "AI features are paused for now. Search, discovery and source-based answers keep working."
    return JSONResponse(status_code=402, content={"detail": detail})


@app.exception_handler(LLMUnavailable)
async def _llm(req: Request, exc):
    log.warning("AI unavailable: %s", str(exc)[:200])
    detail = str(exc) if is_admin(req.headers.get("x-nova-admin", "")) else "AI is temporarily unavailable. Please try again later."
    return JSONResponse(status_code=503, content={"detail": detail})


@app.exception_handler(StorageError)
async def _storage(_req, exc):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal error. The incident was logged."})


# ------------------------------------------------------------------ dependencies
def persona_dep(x_nova_persona: Optional[str] = Header(default="executive")) -> str:
    return x_nova_persona if x_nova_persona in PERSONAS else "member"


def client_dep(x_nova_client: Optional[str] = Header(default="")) -> str:
    c = (x_nova_client or "").strip()
    return c[:64] if c.replace("-", "").isalnum() else ""


def is_admin(x_nova_admin: Optional[str]) -> bool:
    """Open in local development (unless a token is set), token-only in production."""
    token = settings.admin_token
    if not token:
        return not settings.production
    return bool(x_nova_admin) and hmac.compare_digest(x_nova_admin.encode(), token.encode())


def admin_dep(x_nova_admin: Optional[str] = Header(default="")) -> None:
    if is_admin(x_nova_admin):
        return
    if not settings.admin_token:
        raise HTTPException(403, "Admin actions are disabled on this server (NOVA_ADMIN_TOKEN not set)")
    raise HTTPException(401, "Admin token required")


def admin_view(x_nova_admin: Optional[str] = Header(default="")) -> bool:
    """Whether to include AI usage, credits and provider/model details in a response."""
    return is_admin(x_nova_admin)


class RateLimiter:
    """Sliding-window limiter per (bucket, client IP). In-memory: fine for one instance."""

    def __init__(self):
        self.hits: dict[tuple, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, bucket: str, key: str, limit: int, window: float = 3600.0) -> None:
        if limit <= 0:
            return
        now = time.monotonic()
        with self.lock:
            q = self.hits[(bucket, key)]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                retry = int(window - (now - q[0])) + 1
                raise HTTPException(429, f"Rate limit reached for {bucket}. Try again in {retry // 60 + 1} min.",
                                    headers={"Retry-After": str(retry)})
            q.append(now)


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def limit_ai(request: Request) -> None:
    limiter.check("ai", client_ip(request), settings.ai_rate_per_hour)


# ------------------------------------------------------------------ health
@app.get("/healthz", include_in_schema=False)
def healthz():
    """Liveness: process is up (no DB call, so a paused database never causes restart loops)."""
    return {"ok": True}


@app.get("/api/health")
def health(nova: Nova = Depends(get_nova)):
    """Readiness: database reachable, schema version, counts."""
    try:
        db_ok = nova.db.ping()
        sources = nova.db.scalar("SELECT COUNT(*) FROM sources")
    except Exception as e:  # noqa: BLE001
        log.warning("Health check DB failure: %s", type(e).__name__)
        return JSONResponse(status_code=503, content={"ok": False, "database": "unreachable"})
    return {"ok": db_ok, "env": settings.env, "database": nova.db.dialect, "schema": nova.db.schema_version(),
            "embedder": nova.embedder.name, "sources": sources, "seeding": _state["seeding"], "llm": nova.llm.available(),
            "storage": nova.store.backend, "uptime_s": int(time.time() - _state["started"])}


# ------------------------------------------------------------------ settings & AI providers
PUBLIC_SETTINGS = ("env", "llm_enabled", "llm_extraction", "max_upload_mb", "admin_required", "admin_configured")


@app.get("/api/settings")
def get_settings(admin: bool = Depends(admin_view), nova: Nova = Depends(get_nova)):
    common = {"personas": list(PERSONAS), "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
              "seeding": _state["seeding"], "is_admin": admin}
    if not admin:  # regular users: no credits, usage, providers or model details
        pub = nova.settings.public()
        return {**{k: pub[k] for k in PUBLIC_SETTINGS}, "available": nova.llm.available(), **common}
    return {**nova.llm.status(), "embedder_active": nova.embedder.name, "database": nova.db.dialect,
            "storage_status": nova.store.status(), **common}


class SettingsIn(BaseModel):
    llm_provider: Optional[str] = Field(default=None, max_length=20)
    llm_model: Optional[str] = Field(default=None, max_length=120)
    llm_extraction: Optional[bool] = None
    credit_budget: Optional[float] = Field(default=None, ge=0, le=100000)
    daily_credit_cap: Optional[float] = Field(default=None, ge=0, le=100000)


@app.post("/api/settings", dependencies=[Depends(admin_dep)])
def update_settings(body: SettingsIn, nova: Nova = Depends(get_nova)):
    changes = body.model_dump(exclude_none=True)
    if "llm_provider" in changes:
        prov = changes["llm_provider"]
        if not settings.provider_allowed(prov):
            raise HTTPException(400, f"Provider '{prov}' is not available on this server")
        # the model is configured on the server: keep it unless the provider actually changes
        if "llm_model" not in changes and prov != nova.settings.llm_provider:
            changes["llm_model"] = provider_default_model(prov)
    provider = changes.get("llm_provider", nova.settings.llm_provider)
    if "llm_model" in changes and not changes["llm_model"].strip() and provider != "none":
        raise HTTPException(400, "Model must not be empty")
    saved = nova.db.kv_get("runtime_settings", {}) or {}
    for k, v in changes.items():
        setattr(nova.settings, k, v)
        saved[k] = v
    nova.db.kv_set("runtime_settings", saved)
    return get_settings(admin=True, nova=nova)  # caller passed admin_dep


class PingIn(BaseModel):
    provider: Optional[str] = Field(default=None, max_length=20)
    model: Optional[str] = Field(default=None, max_length=120)


@app.post("/api/llm/ping", dependencies=[Depends(admin_dep)])
def llm_ping(body: PingIn = PingIn(), nova: Nova = Depends(get_nova)):
    if body.provider and body.provider not in PROVIDERS:
        raise HTTPException(400, "Unknown provider")
    return nova.llm.ping(body.provider, body.model)


@app.get("/api/llm/models")
def llm_models(provider: str, nova: Nova = Depends(get_nova)):
    if provider not in PROVIDERS or not settings.provider_allowed(provider):
        raise HTTPException(400, "Provider not available")
    return {"provider": provider, "models": nova.llm.list_models(provider)}


@app.get("/api/usage", dependencies=[Depends(admin_dep)])
def usage(nova: Nova = Depends(get_nova)):
    return {"status": nova.llm.status(),
            "recent": nova.db.all("""SELECT purpose, model, prompt_tokens, completion_tokens, cost, cost_source, cached, ok,
                                     latency_ms, created_at FROM llm_usage ORDER BY id DESC LIMIT 50""")}


# ------------------------------------------------------------------ sources
class TextIn(BaseModel):
    content: str = Field(min_length=1, max_length=500_000)
    title: str = Field(default="", max_length=300)
    kind: str = Field(default="", max_length=30)
    project: str = Field(default="", max_length=100)
    team: str = Field(default="", max_length=100)
    authors: str = Field(default="", max_length=300)
    doc_date: str = Field(default="", max_length=30)
    visibility: str = "all"
    use_llm: Optional[bool] = None


def _ingest(nova: Nova, text: str, filename: str, meta: dict, use_llm: Optional[bool],
            original: bytes | None = None, content_type: str = "") -> dict:
    with _ingest_lock:  # serialise writers: keeps versioning consistent
        try:
            return nova.ingest(text, filename=filename, overrides=meta, use_llm=use_llm,
                               original=original, content_type=content_type)
        except ValueError as e:
            raise HTTPException(400, str(e))


def _want_llm(request: Request, flag: Optional[bool]) -> Optional[bool]:
    """AI extraction counts against the caller's AI rate limit."""
    nova = get_nova()
    effective = settings.llm_extraction if flag is None else flag
    if effective and nova.llm.available():
        limit_ai(request)
    return flag


@app.post("/api/sources/text")
def add_text(body: TextIn, request: Request, nova: Nova = Depends(get_nova)):
    limiter.check("uploads", client_ip(request), settings.upload_rate_per_hour)
    meta = body.model_dump(exclude={"content", "use_llm"})
    return _ingest(nova, body.content, "", meta, _want_llm(request, body.use_llm))


@app.post("/api/sources/upload")
async def upload(request: Request, files: list[UploadFile] = File(...), project: str = Form(""), kind: str = Form(""),
                 team: str = Form(""), doc_date: str = Form(""), visibility: str = Form("all"),
                 use_llm: str = Form(""), nova: Nova = Depends(get_nova)):
    if len(files) > settings.max_files_per_upload:
        raise HTTPException(400, f"At most {settings.max_files_per_upload} files per upload")
    max_bytes = int(settings.max_upload_mb * 1024 * 1024)
    flag = None if use_llm == "" else use_llm.lower() in ("1", "true", "on", "yes")
    results = []
    for f in files:
        name = Path(f.filename or "upload.txt").name[:200]
        ext = Path(name).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            results.append({"filename": name, "error": f"Unsupported file type {ext or '(none)'}"})
            continue
        try:
            limiter.check("uploads", client_ip(request), settings.upload_rate_per_hour)
        except HTTPException as e:
            results.append({"filename": name, "error": e.detail})
            continue
        data = await f.read(max_bytes + 1)
        if len(data) > max_bytes:
            results.append({"filename": name, "error": f"File larger than {settings.max_upload_mb:g} MB"})
            continue
        try:
            text = parse_file(name, data)
            r = _ingest(nova, text, name, {"project": project[:100], "kind": kind[:30], "team": team[:100],
                                           "doc_date": doc_date[:30], "visibility": visibility},
                        _want_llm(request, flag), original=data,
                        content_type=f.content_type or mimetypes.guess_type(name)[0] or "")
            results.append({"filename": name, **r})
        except HTTPException as e:
            results.append({"filename": name, "error": e.detail})
        except StorageError as e:
            results.append({"filename": name, "error": str(e)})
        except Exception as e:  # noqa: BLE001 - report per-file failures, keep going
            log.exception("upload failed")
            results.append({"filename": name, "error": f"Could not process file: {type(e).__name__}"})
    return {"results": results}


@app.get("/api/sources")
def list_sources(q: str = "", project: str = "", kind: str = "", include_history: bool = True,
                 persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    visible = nova.visible_sources(persona)
    rows = nova.db.all("""SELECT s.id, s.title, s.kind, s.project, s.team, s.authors, s.doc_date, s.visibility, s.filename, s.summary,
                          s.version, s.superseded_by, s.extraction, s.created_at, LENGTH(s.content) AS chars,
                          (SELECT COUNT(*) FROM memories m WHERE m.source_id=s.id) AS memories,
                          (SELECT COUNT(*) FROM chunks c WHERE c.source_id=s.id) AS chunks,
                          (SELECT COUNT(*) FROM documents d WHERE d.source_id=s.id) AS has_file
                          FROM sources s ORDER BY COALESCE(NULLIF(s.doc_date,''), s.created_at) DESC""")
    out = []
    for r in rows:
        if r["id"] not in visible:
            continue
        if project and (r["project"] or "").lower() != project.lower():
            continue
        if kind and r["kind"] != kind:
            continue
        if not include_history and r["superseded_by"]:
            continue
        if q and q.lower() not in (r["title"] + " " + (r["summary"] or "") + " " + (r["project"] or "")).lower():
            continue
        out.append(r)
    return out


@app.get("/api/sources/{sid}")
def get_source(sid: int, persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    if sid not in nova.visible_sources(persona):
        raise HTTPException(404, "Source not found")
    return nova.source_detail(sid)


@app.get("/api/sources/{sid}/file")
def source_file(sid: int, persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    if sid not in nova.visible_sources(persona):
        raise HTTPException(404, "Source not found")
    found = nova.store.load(sid)
    if not found:
        raise HTTPException(404, "No original file stored for this source")
    meta, data = found
    safe = "".join(ch for ch in meta["filename"] if ch.isalnum() or ch in "._- ")[:120] or "document"
    # always download (never render inline) so uploaded HTML cannot run in NOVA's origin
    return Response(content=data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@app.get("/api/sources/{sid}/diff")
def source_diff(sid: int, against: int, persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    vis = nova.visible_sources(persona)
    if sid not in vis or against not in vis:
        raise HTTPException(404, "Source not found")
    return nova.diff(against, sid)


@app.delete("/api/sources/{sid}", dependencies=[Depends(admin_dep)])
def delete_source(sid: int, nova: Nova = Depends(get_nova)):
    with _ingest_lock:
        if not nova.delete_source(sid):
            raise HTTPException(404, "Source not found")
    return {"deleted": sid}


# ------------------------------------------------------------------ memory
@app.get("/api/memories")
def list_memories(type: str = "", project: str = "", status: str = "", q: str = "", limit: int = Query(200, ge=1, le=1000),
                  persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    if q:
        return search_memories(nova, q, Scope(persona=persona, project=project, include_history=status != "current"),
                               k=limit, types=[type] if type else None)
    visible = nova.visible_sources(persona)
    rows = nova.db.all("""SELECT m.id, m.type, m.title, m.statement, m.rationale, m.evidence, m.status, m.mem_date, m.project,
                          m.source_id, m.confidence, m.origin, m.access_count, s.title AS source_title
                          FROM memories m JOIN sources s ON s.id=m.source_id
                          ORDER BY COALESCE(NULLIF(m.mem_date,''), s.doc_date) DESC, m.id LIMIT ?""", (limit * 3,))
    rows = [r for r in rows if r["source_id"] in visible and (not type or r["type"] == type)
            and (not project or (r["project"] or "").lower() == project.lower()) and (not status or r["status"] == status)]
    return rows[:limit]


@app.get("/api/memories/{mid}")
def get_memory(mid: int, persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    m = nova.db.one("""SELECT m.*, s.title AS source_title, s.kind AS source_kind, s.doc_date FROM memories m
                       JOIN sources s ON s.id=m.source_id WHERE m.id=?""", (mid,))
    if not m or m["source_id"] not in nova.visible_sources(persona):
        raise HTTPException(404, "Memory not found")
    m.pop("embedding", None)
    m.pop("tsv", None)
    m["links"] = nova.db.all("""SELECT l.id, l.relation, l.status, l.detail, l.from_memory, l.to_memory,
                                CASE WHEN l.from_memory=? THEN l.to_memory ELSE l.from_memory END AS other_id,
                                o.statement AS other_statement, os.title AS other_source
                                FROM links l JOIN memories o ON o.id = CASE WHEN l.from_memory=? THEN l.to_memory ELSE l.from_memory END
                                JOIN sources os ON os.id=o.source_id WHERE l.from_memory=? OR l.to_memory=?""", (mid, mid, mid, mid))
    for link in m["links"]:
        link["detail"] = json.loads(link["detail"] or "{}")
    nova.touch_memories([mid])
    return m


# ------------------------------------------------------------------ ask
class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    conversation_id: Optional[int] = None
    mode: str = "auto"                 # auto | extractive
    project: str = Field(default="", max_length=100)
    as_of: str = Field(default="", max_length=10)
    include_history: bool = False


@app.post("/api/ask")
def ask(body: AskIn, request: Request, persona: str = Depends(persona_dep), client: str = Depends(client_dep),
        nova: Nova = Depends(get_nova)):
    mode = body.mode if body.mode in ("auto", "extractive") else "auto"
    if mode == "auto" and nova.llm.available():
        try:
            limit_ai(request)
        except HTTPException:
            mode = "extractive"  # degrade gracefully instead of failing the question
    scope = Scope(persona=persona, project=body.project, as_of=body.as_of, include_history=body.include_history)
    res = answer.ask(nova, body.question, scope, body.conversation_id, mode, client_id=client)
    if not is_admin(request.headers.get("x-nova-admin", "")):
        res.pop("llm", None)  # model, tokens and cost stay internal
    return res


@app.get("/api/search")
def search(q: str = Query(min_length=1, max_length=500), k: int = Query(10, ge=1, le=50), project: str = "", as_of: str = "",
           include_history: bool = False, persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    scope = Scope(persona=persona, project=project, as_of=as_of, include_history=include_history)
    return {"chunks": search_chunks(nova, q, scope, k=k), "memories": search_memories(nova, q, scope, k=k)}


@app.get("/api/conversations")
def conversations(client: str = Depends(client_dep), nova: Nova = Depends(get_nova)):
    return nova.db.all("""SELECT c.id, c.title, c.created_at, COUNT(m.id) AS messages FROM conversations c
                          LEFT JOIN messages m ON m.conversation_id=c.id WHERE c.client_id=?
                          GROUP BY c.id ORDER BY c.id DESC LIMIT 50""", (client,))


@app.get("/api/conversations/{cid}")
def conversation(cid: int, client: str = Depends(client_dep), nova: Nova = Depends(get_nova)):
    if not nova.db.scalar("SELECT id FROM conversations WHERE id=? AND client_id=?", (cid, client)):
        raise HTTPException(404, "Conversation not found")
    msgs = nova.db.all("SELECT id, role, content, payload, created_at FROM messages WHERE conversation_id=? ORDER BY id", (cid,))
    for m in msgs:
        m["payload"] = json.loads(m["payload"] or "{}")
    return {"id": cid, "messages": msgs}


@app.delete("/api/conversations/{cid}")
def delete_conversation(cid: int, client: str = Depends(client_dep), nova: Nova = Depends(get_nova)):
    with nova.db.tx() as c:
        c.execute("DELETE FROM conversations WHERE id=? AND client_id=?", (cid, client))
    return {"deleted": cid}


# ------------------------------------------------------------------ discovery
@app.get("/api/discoveries")
def discoveries(status: str = "", persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    return discovery.list_discoveries(nova, status, persona)


class RadarIn(BaseModel):
    text: str = Field(min_length=10, max_length=5000)
    project: str = Field(default="", max_length=100)


@app.post("/api/radar")
def radar(body: RadarIn, request: Request, persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    limiter.check("radar", client_ip(request), 120 if settings.production else 0)
    return discovery.radar(nova, body.text, Scope(persona=persona), persist=True, project=body.project)


@app.post("/api/discoveries/{did}/explain", dependencies=[Depends(limit_ai)])
def discovery_explain(did: int, nova: Nova = Depends(get_nova)):
    try:
        return discovery.ai_explain(nova, did)
    except KeyError:
        raise HTTPException(404, "Discovery not found")


class StatusIn(BaseModel):
    status: str = Field(max_length=20)


@app.post("/api/discoveries/{did}/feedback")
def discovery_feedback(did: int, body: StatusIn, nova: Nova = Depends(get_nova)):
    try:
        if not discovery.feedback(nova, did, body.status):
            raise HTTPException(404, "Discovery not found")
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ conflicts / decisions / graph
@app.get("/api/conflicts")
def list_conflicts(status: str = "", persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    return conflicts.list_conflicts(nova, status, persona)


@app.post("/api/conflicts/{lid}/verify", dependencies=[Depends(limit_ai)])
def verify_conflict(lid: int, nova: Nova = Depends(get_nova)):
    try:
        return conflicts.verify(nova, lid)
    except KeyError:
        raise HTTPException(404, "Conflict not found")


@app.post("/api/conflicts/{lid}/resolve")
def resolve_conflict(lid: int, body: StatusIn, nova: Nova = Depends(get_nova)):
    try:
        if not conflicts.resolve(nova, lid, body.status):
            raise HTTPException(404, "Conflict not found")
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/decisions")
def decisions(project: str = "", persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    return insights.decisions(nova, persona, project)


@app.get("/api/timeline")
def timeline(project: str = "", persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    return insights.timeline(nova, persona, project)


@app.get("/api/graph")
def graph(persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    return insights.graph(nova, persona)


@app.get("/api/entities/{eid}")
def entity(eid: int, persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    e = insights.entity_detail(nova, eid, persona)
    if not e:
        raise HTTPException(404, "Entity not found")
    return e


@app.get("/api/projects")
def projects(persona: str = Depends(persona_dep), nova: Nova = Depends(get_nova)):
    return insights.projects(nova, persona)


@app.get("/api/projects/{name}/brief")
def project_brief(name: str, request: Request, ai: bool = False, persona: str = Depends(persona_dep),
                  nova: Nova = Depends(get_nova)):
    if ai and nova.llm.available():
        limit_ai(request)
    return insights.project_brief(nova, name, persona, use_llm=ai)


@app.get("/api/insights")
def analytics(persona: str = Depends(persona_dep), admin: bool = Depends(admin_view), nova: Nova = Depends(get_nova)):
    out = insights.analytics(nova, persona)
    if not admin:
        out.pop("llm", None)  # AI usage and credits are tracked internally, shown to admins only
    return out


# ------------------------------------------------------------------ eval / admin
@app.post("/api/eval/run")
def run_eval(with_llm: bool = False, x_nova_admin: Optional[str] = Header(default=""), nova: Nova = Depends(get_nova)):
    if with_llm:
        admin_dep(x_nova_admin)  # spends credits: admin only
    if not GOLDEN.exists():
        raise HTTPException(404, "Golden set not found")
    return _eval_view(evaluation.run(nova, GOLDEN, with_llm=with_llm), is_admin(x_nova_admin))


def _eval_view(rep: dict, admin: bool) -> dict:
    if not admin and isinstance(rep.get("answers"), dict):
        rep = {**rep, "answers": {k: v for k, v in rep["answers"].items() if k != "credits_spent"}}
    return rep


@app.get("/api/eval")
def last_eval(admin: bool = Depends(admin_view), nova: Nova = Depends(get_nova)):
    return _eval_view(nova.db.kv_get("last_eval") or {}, admin)


@app.post("/api/demo/seed", dependencies=[Depends(admin_dep)])
def demo_seed(use_llm: bool = False, nova: Nova = Depends(get_nova)):
    with _ingest_lock:
        res = seed(nova, use_llm=use_llm)
    return {"ingested": len([r for r in res if not r.get("duplicate")]), "results": res}


@app.post("/api/admin/reset", dependencies=[Depends(admin_dep)])
def reset(confirm: str = "", nova: Nova = Depends(get_nova)):
    if confirm != "DELETE":
        raise HTTPException(400, "Pass confirm=DELETE to wipe all knowledge (LLM usage history is kept)")
    with _ingest_lock:
        nova.reset()
    return {"reset": True}


@app.post("/api/admin/reindex", dependencies=[Depends(admin_dep)])
def reindex(nova: Nova = Depends(get_nova)):
    with _ingest_lock:
        return nova.reembed_all()


@app.get("/api/admin/check", dependencies=[Depends(admin_dep)])
def admin_check():
    return {"ok": True}


# ------------------------------------------------------------------ UI
if FRONTEND.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return HTMLResponse(_index_html(), headers={"Cache-Control": "no-cache"})
