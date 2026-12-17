"""Durable reservations shared by the CLI and the single local web worker."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from threading import Event, Thread
from uuid import uuid4

from filelock import FileLock, Timeout

from .config import Config
from .predict import PassEvent, find_passes
from .runner import Work, capture, execute
from .tle import catalog
from .utils import utc_now

log = logging.getLogger(__name__)


class Conflict(ValueError):
    pass


class Queue:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        cfg.paths.cache.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, kind TEXT, start REAL, end REAL, deadline REAL,
                norad INTEGER, payload TEXT, status TEXT, message TEXT DEFAULT '')""")
            db.execute("CREATE INDEX IF NOT EXISTS pending ON jobs(status,kind,start)")

    @contextmanager
    def db(self):
        with (
            closing(sqlite3.connect(self.cfg.paths.cache / "station.sqlite3", timeout=10)) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            yield db

    def reserve(self, work: Work) -> str:
        kind = "capture" if work.pass_id else "decode"
        key = work.start.strftime("%Y%m%d_%H%M%S_") + uuid4().hex[:12]
        stop = work.los or work.end
        with self.db() as db:
            # Serialize the conflict check and insert, even across processes.
            db.execute("BEGIN IMMEDIATE")
            if stop <= utc_now():
                raise Conflict("Window expired")
            if (
                kind == "capture"
                and db.execute(
                    """SELECT 1 FROM jobs WHERE kind='capture' AND status IN ('queued','running')
                   AND start < ? AND end > ?""",
                    (work.end.timestamp(), work.start.timestamp()),
                ).fetchone()
            ):
                raise Conflict("Another reservation overlaps this window, including margins")
            if kind == "decode" and any(
                Work.model_validate_json(row[0]).recording == work.recording
                for row in db.execute(
                    "SELECT payload FROM jobs WHERE kind='decode' AND status IN ('queued','running')"
                )
            ):
                raise Conflict("This recording is already queued")
            db.execute(
                """INSERT INTO jobs(id,kind,start,end,deadline,norad,payload,status)
                          VALUES(?,?,?,?,?,?,?,'queued')""",
                (
                    key,
                    kind,
                    work.start.timestamp(),
                    work.end.timestamp(),
                    stop.timestamp(),
                    work.norad,
                    work.model_dump_json(),
                ),
            )
        return key

    def cancel(self, key: str):
        with self.db() as db:
            if not db.execute(
                "UPDATE jobs SET status='cancelled' WHERE id=? AND status='queued'", (key,)
            ).rowcount:
                raise Conflict("Only queued jobs can be cancelled")

    def list(self) -> list[dict]:
        with self.db() as db:
            rows = db.execute("""SELECT * FROM jobs WHERE status IN ('queued','running')
                               ORDER BY start""").fetchall()
            rows += db.execute("""SELECT * FROM jobs WHERE status NOT IN ('queued','running')
                               ORDER BY start DESC LIMIT 100""").fetchall()
            return [
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "status": r["status"],
                    "message": r["message"],
                    "work": Work.model_validate_json(r["payload"]),
                }
                for r in rows
            ]

    def claim(self, kind: str, now: datetime):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """UPDATE jobs SET status='missed',message='Window expired'
                       WHERE status='queued' AND deadline<=?""",
                (now.timestamp(),),
            )
            row = db.execute(
                """SELECT * FROM jobs WHERE status='queued' AND kind=? AND start<=?
                            ORDER BY start LIMIT 1""",
                (kind, now.timestamp()),
            ).fetchone()
            if row:
                db.execute("UPDATE jobs SET status='running' WHERE id=?", (row["id"],))
                return row["id"], Work.model_validate_json(row["payload"])
        return None

    def finish(self, key: str, status: str, message: str):
        with self.db() as db:
            db.execute("UPDATE jobs SET status=?,message=? WHERE id=?", (status, message, key))
        log.info("%s %s: %s", key, status, message)

    def auto_work(self, p: PassEvent) -> Work:
        if p.mode == "LRPT":
            with self.db() as db:
                history = db.execute(
                    """SELECT status,payload FROM jobs WHERE norad=? AND
                    status IN ('failed','decoded','frames') ORDER BY start DESC LIMIT 2""",
                    (p.norad,),
                ).fetchall()
            # Try the alternate profile once, then return to primary.
            if (
                len(history) == 2
                and all(row["status"] == "failed" for row in history)
                and Work.model_validate_json(history[0]["payload"]).pipeline
                == self.cfg.pipelines.primary
            ):
                return capture(self.cfg, p, self.cfg.qth, "alternate")
        return capture(self.cfg, p, self.cfg.qth)

    def worker(self, kind: str, stop: Event):
        # The OS releases this lease after a crash. Only its new owner may mark
        # abandoned jobs interrupted. Offline work never blocks the radio.
        lease = FileLock(str(self.cfg.paths.cache / f"{kind}.lock"), timeout=0)
        while not stop.is_set():
            try:
                with lease:
                    with self.db() as db:
                        db.execute(
                            """UPDATE jobs SET status='interrupted',message='Worker restarted'
                                      WHERE kind=? AND status='running'""",
                            (kind,),
                        )
                    while not stop.is_set():
                        job = self.claim(kind, utc_now())
                        if not job:
                            stop.wait(1)
                            continue
                        key, work = job
                        try:
                            status, message = execute(self.cfg, work, key, stop)
                        except Exception:
                            log.exception("Job %s failed", key)
                            status, message = "failed", "Execution failed. Check station log."
                        self.finish(key, status, message)
            except Timeout:
                stop.wait(2)
            except Exception:
                log.exception("Worker error")
                stop.wait(5)

    @contextmanager
    def workers(self):
        stop = Event()
        threads = [
            Thread(target=self.worker, args=(kind, stop), name=kind)
            for kind in ("capture", "decode")
        ]
        for thread in threads:
            thread.start()
        try:
            yield stop
        finally:
            stop.set()
            for thread in threads:
                thread.join()

    def replenish(self, now: datetime):
        cfg = self.cfg
        passes = find_passes(cfg, catalog(cfg.paths, now), cfg.plan(), now)
        existing = self.list()
        for p in sorted(passes, key=lambda p: -p.elevation):
            # Plan a short rolling horizon so the next opportunity can reflect
            # improved elements and the outcome of the last reception.
            if p.aos > now + timedelta(minutes=45):
                continue
            if any(
                j["work"].norad == p.norad and j["work"].los > p.aos and j["work"].aos < p.los
                for j in existing
            ):
                continue
            try:
                key = self.reserve(self.auto_work(p))
                log.info("Reserved %s for %s", key, p.satellite)
            except Conflict as error:
                log.info("Skipped %s: %s", p.satellite, error)
