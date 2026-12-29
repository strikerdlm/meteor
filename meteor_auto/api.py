"""Loopback-only HTTP adapter to the same planner, queue and runner as the CLI."""

import logging
import shutil
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from filelock import Timeout
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, inspection
from .config import Config, Plan, Settings
from .predict import find_passes
from .runner import Decode, Profile, capture, command, decode, inside, inventory, recordings
from .scheduler import Conflict, Queue
from .tle import TARGETS, catalog
from .utils import utc_now

log = logging.getLogger(__name__)


class Choice(Settings):
    forecast: str
    pass_id: str
    profile: Profile = "primary"


def create_app(cfg: Config) -> FastAPI:
    queue = Queue(cfg)
    forecasts = OrderedDict()
    guard = Lock()

    @asynccontextmanager
    async def lifespan(_):
        with queue.workers():
            yield

    app = FastAPI(title="Meteor", version=__version__, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # No CORS. Require a header that cross-site forms cannot set, and also
        # reject non-local origins. The CLI never listens on a public interface.
        if request.method not in {"HEAD", "GET"}:
            origin = request.headers.get("origin")
            if request.headers.get("x-meteor") != "1" or (
                origin and origin != f"http://{request.headers.get('host')}"
            ):
                return JSONResponse({"detail": "Use the local console or X-Meteor header"}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ValueError)
    async def invalid(_, exc):
        return JSONResponse(
            {"detail": str(exc)}, status_code=409 if isinstance(exc, Conflict) else 422
        )

    def available():
        return shutil.which(cfg.satdump.path) is not None

    def check_binary():
        if not available():
            raise HTTPException(409, "SatDump unavailable. Configure satdump.path and restart.")

    @app.get("/api/station")
    def station():
        return {
            "plan": cfg.plan(),
            "version": __version__,
            "timezone": cfg.timezone,
            "radio": cfg.satdump.model_dump(exclude={"path", "http_bind"}),
            "frequencies": cfg.frequencies,
            "pipelines": cfg.pipelines,
            "ready": available(),
            "time": utc_now(),
        }

    @app.post("/api/forecast")
    def forecast(plan: Plan):
        with guard:
            now = utc_now()
            try:
                orbits = catalog(cfg.paths, now)
                passes = find_passes(cfg, orbits, plan, now)
            except (ValueError, KeyError, TypeError, OverflowError, OSError, Timeout) as exc:
                log.exception("Cannot forecast")
                raise HTTPException(
                    503,
                    "Recent orbital data unavailable. Check the station log or set paths.elements.",
                ) from exc
            key = uuid4().hex
            forecasts[key] = (now, plan, {p.id: p for p in passes})
            if len(forecasts) > 32:
                forecasts.popitem(last=False)
            relevant = {
                n
                for n in TARGETS
                if plan.band == "all" or (plan.band == "lrpt") == (n in (57166, 59051))
            }
            missing = [TARGETS[n] for n in sorted(relevant - orbits.satellites.keys())]
            warnings = [orbits.warning] if orbits.warning else []
            if missing:
                warnings.append("Missing or stale elements for " + ", ".join(missing))
            if any(
                now + timedelta(hours=plan.lookahead) - sat.epoch.utc_datetime() > timedelta(days=7)
                for n, sat in orbits.satellites.items()
                if n in relevant
            ):
                warnings.append("Forecast clipped at seven days from the orbit epoch.")
            return {
                "id": key,
                "time": now,
                "source": orbits.source,
                "passes": passes,
                "warnings": warnings,
            }

    def select(choice: Choice):
        with guard:
            entry = forecasts.get(choice.forecast)
            if not entry or utc_now() - entry[0] > timedelta(minutes=10):
                raise Conflict("Forecast expired. Refresh passes.")
            event = entry[2].get(choice.pass_id)
            if not event or event.los <= utc_now():
                raise Conflict("This pass is unavailable. Refresh passes.")
            return capture(cfg, event, entry[1].qth, choice.profile)

    @app.post("/api/preview")
    def preview(choice: Choice):
        work = select(choice)
        args = command(cfg, work, Path("destination"), utc_now())
        args[0] = "satdump"
        args[args.index(str(Path("destination").resolve()))] = "<output>"
        return {"work": work, "command": args, "ready": available()}

    @app.post("/api/captures", status_code=201)
    def schedule(choice: Choice):
        check_binary()
        return {"id": queue.reserve(select(choice))}

    @app.get("/api/recordings")
    def inbox():
        return list(recordings(cfg).values())

    @app.post("/api/decodes", status_code=201)
    def process_file(request: Decode):
        check_binary()
        return {"id": queue.reserve(decode(cfg, request))}

    @app.get("/api/jobs")
    def jobs():
        return queue.list()

    @app.delete("/api/jobs/{key}")
    def cancel(key: str):
        queue.cancel(key)
        return {"id": key}

    def products(key: str):
        if not any(job["id"] == key for job in queue.list()):
            raise HTTPException(404, "Unknown job")
        folder = cfg.paths.outputs / key
        if folder.is_symlink() or not folder.resolve().is_relative_to(cfg.paths.outputs.resolve()):
            raise HTTPException(404, "Unavailable output")
        return folder, inventory(folder)

    @app.get("/api/jobs/{key}/files")
    def files(key: str):
        return products(key)[1]

    def finished(key: str):
        job = next((j for j in queue.list() if j["id"] == key), None)
        if not job or job["status"] in {"queued", "running", "cancelled", "missed"}:
            raise HTTPException(409, "Choose a finished run")
        return job

    @app.get("/api/jobs/{key}/inspection")
    def inspect_job(
        key: str, page: int = Query(default=0, ge=0, le=10_000), against: str | None = None
    ):
        job = finished(key)
        folder, items = products(key)
        ids = inspection.source_ids(folder)
        peers = []
        for candidate in queue.list():
            other = candidate["id"]
            if (
                not ids
                or other == key
                or candidate["status"] in {"queued", "running", "cancelled", "missed"}
                or (candidate["kind"] != "decode" and job["kind"] != "decode")
            ):
                continue
            path = cfg.paths.outputs / other
            if path.is_symlink() or path.resolve().parent != cfg.paths.outputs.resolve():
                continue
            if ids.intersection(inspection.source_ids(path)):
                peers.append(
                    {
                        "id": other,
                        "pipeline": candidate["work"].pipeline,
                        "status": candidate["status"],
                        "start": candidate["work"].start,
                    }
                )
        if against is not None and not any(p["id"] == against for p in peers):
            raise HTTPException(409, "These runs lack a common recording fingerprint")
        return {
            **inspection.sheet(folder, items, page),
            "id": key,
            "pipeline": job["work"].pipeline,
            "status": job["status"],
            "peers": peers,
        }

    def selected(key: str, choice: inspection.Selection):
        finished(key)
        folder, items = products(key)
        image = next((i for i in inspection.images(items) if i["name"] == choice.name), None)
        if not image:
            raise HTTPException(404, "Unknown image")
        return inspection.preview(folder, image, tuple(choice.mask))

    @app.post("/api/jobs/{key}/thumbnail")
    def masked(key: str, choice: inspection.Selection):
        return selected(key, choice)

    @app.post("/api/jobs/{key}/vision")
    def vision(key: str, approval: inspection.Approval):
        thumb = selected(key, approval)
        try:
            return {"name": thumb["name"], "findings": inspection.review(thumb, approval)}
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc

    @app.get("/api/jobs/{key}/file")
    def download(key: str, name: str):
        folder, items = products(key)
        product = next((i for i in items if i["name"] == name), None)
        if not product:
            raise HTTPException(404, "Unknown product")
        path = inside(folder, name)
        return FileResponse(
            path,
            filename=path.name,
            content_disposition_type="inline" if product["image"] else "attachment",
        )

    @app.get("/api/logs")
    def logs():
        path = cfg.paths.logs / "meteor-auto.log"
        if not path.is_file() or path.is_symlink():
            return {"text": ""}
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 20000))
            return {"text": stream.read(20000).decode(errors="replace")}

    static = Path(__file__).with_name("static")
    if (static / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static, html=True), name="console")
    else:

        @app.get("/")
        def instructions():
            return {
                "console": "Build the UI with npm ci and npm run build in frontend, then restart.",
                "api": "/docs",
            }

    return app
