"""FastAPI application for Midnight Casefile (Twilio Voice AI Hackathon Track 2)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api import http_routes, twiml_routes, ws_routes
from case_engine.case_loader import list_case_ids, load_case
# casegen disabled: project now runs with a single offline case
# from case_engine.casegen.generator import CaseGenerator, CaseJobs
from case_engine.clock import Clock
from case_engine.llm.gateway import LLMGateway
from case_engine.session_runtime import Registry
from persistence.db import Database
from persistence.repo import Repo
from settings import Settings, get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.db_path)
        repo = Repo(db)

        def telemetry(sid: str, data: dict) -> None:
            if repo.get_session(sid):
                repo.add_event(sid, "llm.call", "debug", data)

        for case_id in list_case_ids(settings.cases_dir):
            load_case(case_id, directory=settings.cases_dir)  # fail fast on an invalid case file
        clock = Clock(settings.game_time_scale)
        gateway = LLMGateway(settings, telemetry=telemetry)
        app.state.settings = settings
        app.state.repo = repo
        app.state.clock = clock
        app.state.gateway = gateway
        app.state.registry = Registry(repo, settings, gateway, clock)
        # casegen disabled:
        # app.state.jobs = CaseJobs(CaseGenerator(settings, gateway, repo))
        yield
        # await app.state.jobs.shutdown()
        await app.state.registry.shutdown()
        db.close()

    app = FastAPI(title="Midnight Casefile API", version="0.1.0", lifespan=lifespan)
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins or ["*"], allow_methods=["*"], allow_headers=["*"])
    app.include_router(http_routes.router)
    app.include_router(twiml_routes.router)
    app.include_router(ws_routes.router)

    if FRONTEND_DIST.exists():
        assets = FRONTEND_DIST / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str) -> FileResponse:
            candidate = FRONTEND_DIST / full_path
            if full_path and candidate.is_file() and FRONTEND_DIST in candidate.resolve().parents:
                return FileResponse(candidate)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


app = create_app()
