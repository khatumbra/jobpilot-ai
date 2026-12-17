"""FastAPI application.

Security model: meant for one user on their own machine. It listens on
127.0.0.1, checks the Host header (DNS rebinding), rejects cross-site browser
requests, and can require an API token when deployed.
"""
from __future__ import annotations

import secrets
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app.agents.tracking_agent import DuplicateApplicationError, MockJobError
from app.agents.application_agent import ApprovalError
from app.backend.routes import applications, jobs, resumes, system
from app.database.connection import init_db
from app.database.repositories import NotFoundError
from app.services.job_sources.base import SourceError
from app.utils.config import get_config
from app.utils.logging import get_logger

log = get_logger("api")


def require_token(x_api_token: str = Header(default="")) -> None:
    expected = get_config().jobpilot_api_token
    if expected and not secrets.compare_digest(x_api_token.encode(), expected.encode()):
        raise HTTPException(401, "Missing or invalid API token")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="JobPilot AI", version="1.0.0", lifespan=lifespan)
    hosts = [h.strip() for h in get_config().allowed_hosts.split(",") if h.strip()]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.middleware("http")
    async def block_cross_site(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and request.method not in ("GET", "HEAD", "OPTIONS"):
            if urlsplit(origin).hostname not in hosts:
                return JSONResponse({"detail": "Cross-site requests are not allowed"}, 403)
        return await call_next(request)

    # Most specific first: FastAPI picks the handler for the closest exception class.
    for error_type, code in (
        (NotFoundError, 404), (DuplicateApplicationError, 409), (MockJobError, 409), (ApprovalError, 409),
        (SourceError, 400), (ValueError, 400),
    ):
        def handler(_request, error, code=code):
            return JSONResponse({"detail": str(error)}, code)

        app.add_exception_handler(error_type, handler)

    @app.exception_handler(Exception)
    async def unexpected(_request, error):
        log.error("Unhandled %s", type(error).__name__)
        return JSONResponse({"detail": "Internal error. See the server log."}, 500)

    api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])
    for module in (resumes, jobs, applications, system):
        api.include_router(module.router)
    app.include_router(api)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()
