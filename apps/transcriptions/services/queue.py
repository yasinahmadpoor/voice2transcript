"""Persistent SQLite queue, owned by one API process with dedicated workers."""

import fcntl
import json
import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from .execution import JobCancelled, cancellation_scope, check_cancelled
from .checkpoints import SCHEMA, CheckpointMismatch, checkpoint_scope

logger = logging.getLogger(__name__)
FAILED_UPLOAD_TTL = 24 * 60 * 60
INTERRUPTED = "The server restarted while this recording was processing. Resume or retry this job."
FAILED = "Transcription failed. Check the recording and provider configuration, then resume or retry."


class QueueFull(Exception):
    pass


class JobNotFound(Exception):
    pass


class JobConflict(Exception):
    pass


class JobQueue:
    def __init__(
        self, directory: Path, runner: Callable, workers: int = 2, max_pending: int = 20
    ):
        if not 1 <= workers <= 16 or max_pending < workers:
            raise ValueError(
                "TRANSCRIPTION_WORKERS must be 1–16 and MAX_PENDING_JOBS must be at least the worker count."
            )
        self.directory = Path(directory)
        self.uploads = self.directory / "uploads"
        self.uploads.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.database = self.directory / "jobs.sqlite3"
        self.runner = runner
        self.workers = workers
        self.max_pending = max_pending
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []
        self._lock_file = None
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL, owner TEXT NOT NULL, filename TEXT NOT NULL,
                input_path TEXT NOT NULL, settings TEXT NOT NULL,
                status TEXT NOT NULL, created_at REAL NOT NULL, queued_at REAL NOT NULL,
                started_at REAL, finished_at REAL, transcript TEXT, error TEXT,
                interrupted INTEGER NOT NULL DEFAULT 0, request_key TEXT
            )""")
            if "request_key" not in {
                row[1] for row in db.execute("PRAGMA table_info(jobs)")
            }:
                db.execute("ALTER TABLE jobs ADD COLUMN request_key TEXT")
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS jobs_request_key ON jobs(owner, request_key) WHERE request_key IS NOT NULL"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS jobs_pending ON jobs(status, queued_at, sequence)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner, sequence)")
            db.execute(SCHEMA)
            # The Django migration owns the statistics table.
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='transcription_completions'"
            ).fetchone():
                db.execute("""
                    CREATE TRIGGER IF NOT EXISTS record_transcription_completion
                    AFTER UPDATE OF status ON jobs
                    WHEN OLD.status <> 'completed' AND NEW.status = 'completed'
                    BEGIN
                        INSERT INTO transcription_completions (finished_at)
                        VALUES (NEW.finished_at);
                    END
                """)
        self.database.chmod(0o600)

    @contextmanager
    def _db(self):
        connection = sqlite3.connect(self.database, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def start(self) -> None:
        if self._lock_file is not None:
            raise RuntimeError("Queue is already started.")
        lock_file = (self.directory / "worker.lock").open("a")
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            lock_file.close()
            raise RuntimeError(
                "Another queue process is using JOB_DATA_DIR. Run exactly one web server worker process."
            ) from exc
        self._lock_file = lock_file
        try:
            with self._db() as db:
                db.execute(
                    "UPDATE jobs SET status='failed', interrupted=1, error=?, finished_at=? WHERE status='processing'",
                    (INTERRUPTED, time.time()),
                )
                db.execute(
                    "UPDATE jobs SET status='cancelled', error=NULL, finished_at=? WHERE status='cancelling'",
                    (time.time(),),
                )
                referenced = {
                    row[0] for row in db.execute("SELECT input_path FROM jobs")
                }
            # Startup happens before accepting uploads, so uncommitted files are safe to remove.
            for path in self.uploads.iterdir():
                if path.is_file() and str(path) not in referenced:
                    path.unlink(missing_ok=True)
            self.cleanup_failed_uploads()
            self._stop.clear()
            self._threads = [
                threading.Thread(
                    target=self._worker, name=f"transcription-{i + 1}", daemon=True
                )
                for i in range(self.workers)
            ]
            for thread in self._threads:
                thread.start()
        except Exception:
            self.stop()
            raise

    def stop(self, timeout: float = 2) -> None:
        self._stop.set()
        self._wake.set()
        deadline = time.monotonic() + timeout
        for thread in self._threads:
            thread.join(max(0, deadline - time.monotonic()))
        # A live worker retains the process lock until it ends or the process exits.
        if (
            not any(thread.is_alive() for thread in self._threads)
            and self._lock_file is not None
        ):
            self._lock_file.close()
            self._lock_file = None

    def _check_capacity(self, db) -> None:
        count = db.execute(
            "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'processing', 'cancelling')"
        ).fetchone()[0]
        if count >= self.max_pending:
            raise QueueFull("The transcription queue is full. Please try again later.")

    def check_capacity(self) -> None:
        with self._db() as db:
            self._check_capacity(db)

    def find_request(self, owner: str, request_key: str) -> dict | None:
        with self._db() as db:
            row = db.execute(
                self._select + " WHERE owner=? AND request_key=?", (owner, request_key)
            ).fetchone()
        return self._public(row) if row is not None else None

    def enqueue(
        self,
        job_id: str,
        owner: str,
        filename: str,
        path: Path,
        settings: dict,
        request_key: str | None = None,
    ) -> dict:
        now = time.time()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if request_key is not None:
                existing = db.execute(
                    self._select + " WHERE owner=? AND request_key=?",
                    (owner, request_key),
                ).fetchone()
                if existing is not None:
                    return self._public(existing)
            self._check_capacity(db)
            db.execute(
                "INSERT INTO jobs(id, owner, filename, input_path, settings, status, created_at, queued_at, request_key) VALUES(?,?,?,?,?,'queued',?,?,?)",
                (
                    job_id,
                    owner,
                    filename,
                    str(path),
                    json.dumps(settings),
                    now,
                    now,
                    request_key,
                ),
            )
        self._wake.set()
        return self.get(job_id, owner)

    def _claim(self):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY queued_at, sequence LIMIT 1"
            ).fetchone()
            if row is not None:
                started_at = time.time()
                db.execute(
                    "UPDATE jobs SET status='processing', started_at=? WHERE id=?",
                    (started_at, row["id"]),
                )
                row = dict(row) | {"started_at": started_at}
            return row

    def _worker(self) -> None:
        next_cleanup = time.monotonic() + 60
        while not self._stop.is_set():
            try:
                if time.monotonic() >= next_cleanup:
                    self.cleanup_failed_uploads()
                    next_cleanup = time.monotonic() + 60
                row = self._claim()
                if self._stop.is_set():
                    if row is not None:
                        with self._db() as db:
                            db.execute(
                                "UPDATE jobs SET status='queued', started_at=NULL WHERE id=? AND status='processing'",
                                (row["id"],),
                            )
                            db.execute(
                                "UPDATE jobs SET status='cancelled', finished_at=? WHERE id=? AND status='cancelling'",
                                (time.time(), row["id"]),
                            )
                    break
                if row is None:
                    self._wake.wait(0.5)
                    self._wake.clear()
                    continue
                self._process(row)
            except Exception:
                logger.exception("Queue worker failed")
                self._stop.wait(0.5)

    def _process(self, row) -> None:
        path = Path(row["input_path"])
        try:
            with (
                cancellation_scope(lambda: self._cancel_requested(row["id"])),
                checkpoint_scope(self.database, row["id"], row["started_at"]),
            ):
                check_cancelled()
                settings = json.loads(row["settings"])
                provider = settings.get("provider", "env")
                options = {"provider": provider} if provider != "env" else {}
                text = self.runner(
                    path,
                    settings["model"],
                    settings["chunk_minutes"],
                    settings["language_hint"],
                    settings["fallback_model"],
                    settings.get("effective_prompt", settings["prompt"]),
                    **options,
                )
                check_cancelled()
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("Transcription returned no text.")
        except JobCancelled:
            if self._stop.is_set():
                with self._db() as db:
                    db.execute(
                        "UPDATE jobs SET status='failed', interrupted=1, error=?, finished_at=? WHERE id=? AND status='processing'",
                        (INTERRUPTED, time.time(), row["id"]),
                    )
        except CheckpointMismatch:
            with self._db() as db:
                db.execute(
                    "UPDATE jobs SET status='failed', error=?, finished_at=? WHERE id=? AND status='processing'",
                    (CheckpointMismatch.MESSAGE, time.time(), row["id"]),
                )
        except Exception:
            logger.exception("Transcription job %s failed", row["id"])
            with self._db() as db:
                db.execute(
                    "UPDATE jobs SET status='failed', error=?, finished_at=? WHERE id=? AND status='processing'",
                    (FAILED, time.time(), row["id"]),
                )
        else:
            with self._db() as db:
                updated = db.execute(
                    "UPDATE jobs SET status='completed', transcript=?, error=NULL, finished_at=? WHERE id=? AND status='processing'",
                    (text, time.time(), row["id"]),
                )
                if updated.rowcount:
                    db.execute(
                        "DELETE FROM job_checkpoints WHERE job_id=?", (row["id"],)
                    )
        finally:
            with self._db() as db:
                db.execute(
                    "UPDATE jobs SET status='cancelled', transcript=NULL, error=NULL, finished_at=? WHERE id=? AND status='cancelling'",
                    (time.time(), row["id"]),
                )
                status = db.execute(
                    "SELECT status FROM jobs WHERE id=?", (row["id"],)
                ).fetchone()
            if status is not None and status["status"] == "completed":
                path.unlink(missing_ok=True)

    def _cancel_requested(self, job_id):
        if self._stop.is_set():
            return True
        with self._db() as db:
            row = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
        return row is None or row["status"] in {"cancelling", "cancelled"}

    @staticmethod
    def _public(row) -> dict:
        completed, total = row["completed_chunks"], row["total_chunks"]
        retryable = (
            row["status"] in {"failed", "cancelled"}
            and Path(row["input_path"]).is_file()
        )
        restart_required = row["error"] == CheckpointMismatch.MESSAGE
        return {
            key: row[key]
            for key in (
                "id",
                "filename",
                "status",
                "created_at",
                "queued_at",
                "started_at",
                "finished_at",
                "error",
                "queue_position",
            )
        } | {
            "interrupted": bool(row["interrupted"]),
            "retryable": retryable,
            "progress": {"completed_chunks": completed, "total_chunks": total},
            "resumable": retryable and completed > 0 and not restart_required,
            "restart_required": restart_required,
        }

    _select = """SELECT id, owner, filename, status, input_path, created_at, queued_at, started_at, finished_at, error, interrupted,
        CASE WHEN status='queued' THEN (SELECT COUNT(*) FROM jobs q WHERE q.status='queued'
          AND (q.queued_at < jobs.queued_at OR (q.queued_at = jobs.queued_at AND q.sequence <= jobs.sequence)))
        ELSE 0 END AS queue_position,
        CASE WHEN json_valid(job_checkpoints.plan) THEN json_array_length(job_checkpoints.plan) ELSE 0 END AS total_chunks,
        CASE WHEN json_valid(job_checkpoints.completed) THEN (SELECT COUNT(*) FROM json_each(job_checkpoints.completed)) ELSE 0 END AS completed_chunks FROM jobs
        LEFT JOIN job_checkpoints ON job_checkpoints.job_id=jobs.id"""

    def get(self, job_id: str, owner: str) -> dict:
        with self._db() as db:
            row = db.execute(
                self._select + " WHERE id=? AND owner=?", (job_id, owner)
            ).fetchone()
        if row is None:
            raise JobNotFound("Job not found.")
        return self._public(row)

    def list(self, owner: str, limit: int = 50) -> dict:
        with self._db() as db:
            rows = db.execute(
                self._select + " WHERE owner=? ORDER BY sequence DESC LIMIT ?",
                (owner, limit),
            ).fetchall()
            counts = dict(
                db.execute(
                    "SELECT status, COUNT(*) FROM jobs GROUP BY status"
                ).fetchall()
            )
        return {
            "jobs": [self._public(row) for row in rows],
            "max_active": self.workers,
            "active": counts.get("processing", 0) + counts.get("cancelling", 0),
            "queued": counts.get("queued", 0),
        }

    def result(self, job_id: str, owner: str) -> str:
        with self._db() as db:
            row = db.execute(
                "SELECT status, transcript FROM jobs WHERE id=? AND owner=?",
                (job_id, owner),
            ).fetchone()
        if row is None:
            raise JobNotFound("Job not found.")
        if row["status"] != "completed":
            raise JobConflict("The transcript is not ready yet.")
        return row["transcript"]

    def context(self, job_id: str, owner: str) -> dict:
        with self._db() as db:
            row = db.execute(
                "SELECT settings FROM jobs WHERE id=? AND owner=?", (job_id, owner)
            ).fetchone()
        if row is None:
            raise JobNotFound("Job not found.")
        settings = json.loads(row["settings"])
        return {
            "meeting_description": settings.get("meeting_description", ""),
            "participants": settings.get("participants", []),
            "prompt": settings.get("prompt", ""),
            "effective_prompt": settings.get(
                "effective_prompt", settings.get("prompt", "")
            ),
        }

    def retry(self, job_id: str, owner: str, restart: bool = False) -> dict:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status, input_path FROM jobs WHERE id=? AND owner=?",
                (job_id, owner),
            ).fetchone()
            if row is None:
                raise JobNotFound("Job not found.")
            if (
                row["status"] not in {"failed", "cancelled"}
                or not Path(row["input_path"]).is_file()
            ):
                raise JobConflict(
                    "This job cannot be retried. Upload the recording again."
                )
            self._check_capacity(db)
            if restart:
                db.execute("DELETE FROM job_checkpoints WHERE job_id=?", (job_id,))
            db.execute(
                "UPDATE jobs SET status='queued', queued_at=?, started_at=NULL, finished_at=NULL, error=NULL, interrupted=0 WHERE id=?",
                (time.time(), job_id),
            )
        self._wake.set()
        return self.get(job_id, owner)

    def cancel(self, job_id: str, owner: str) -> dict:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status FROM jobs WHERE id=? AND owner=?", (job_id, owner)
            ).fetchone()
            if row is None:
                raise JobNotFound("Job not found.")
            if row["status"] == "queued":
                db.execute(
                    "UPDATE jobs SET status='cancelled', finished_at=?, error=NULL WHERE id=?",
                    (time.time(), job_id),
                )
            elif row["status"] == "processing":
                db.execute("UPDATE jobs SET status='cancelling' WHERE id=?", (job_id,))
            elif row["status"] not in {"cancelling", "cancelled"}:
                raise JobConflict("Only queued or processing jobs can be cancelled.")
        self._wake.set()
        return self.get(job_id, owner)

    def delete(self, job_id: str, owner: str) -> None:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status, input_path FROM jobs WHERE id=? AND owner=?",
                (job_id, owner),
            ).fetchone()
            if row is None:
                raise JobNotFound("Job not found.")
            if row["status"] in {"processing", "cancelling"}:
                raise JobConflict(
                    "A processing job cannot be removed until it finishes."
                )
            db.execute("DELETE FROM job_checkpoints WHERE job_id=?", (job_id,))
            db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        Path(row["input_path"]).unlink(missing_ok=True)

    def cleanup_failed_uploads(self) -> None:
        # Hold the write transaction so a retry cannot claim an expiring file.
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT id, input_path FROM jobs WHERE status='completed' OR (status IN ('failed', 'cancelled') AND finished_at<?)",
                (time.time() - FAILED_UPLOAD_TTL,),
            ).fetchall()
            for row in rows:
                Path(row["input_path"]).unlink(missing_ok=True)
                db.execute("DELETE FROM job_checkpoints WHERE job_id=?", (row["id"],))
