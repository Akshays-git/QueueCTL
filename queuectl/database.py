"""
queuectl/database.py
"""

import sqlite3
import os
import uuid
from datetime import datetime, timedelta
from typing import Optional, Dict, List
from contextlib import contextmanager

DB_PATH = os.environ.get("QUEUECTL_DB", "queuectl.db")


def init_db():
    """Initialize database schema with additional fields."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            command TEXT NOT NULL,
            state TEXT DEFAULT 'pending',
            attempts INTEGER DEFAULT 0,
            max_retries INTEGER DEFAULT 3,
            priority INTEGER DEFAULT 0,                 -- NEW
            timeout INTEGER DEFAULT 300,                -- NEW
            run_at DATETIME DEFAULT CURRENT_TIMESTAMP,  -- NEW
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            next_run_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            stdout TEXT DEFAULT '',
            stderr TEXT DEFAULT '',
            duration REAL DEFAULT 0.0                   -- NEW
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS config (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_jobs_state_run
        ON jobs(state, next_run_at, priority DESC)
    """)

    # Insert defaults
    defaults = {
        "backoff_base": "2",
        "max_backoff": "3600",
        "default_timeout": "300",
        "default_priority": "0",
    }
    for key, val in defaults.items():
        cursor.execute("INSERT OR IGNORE INTO config (key, value) VALUES (?, ?)", (key, val))

    conn.commit()
    conn.close()


@contextmanager
def get_db():
    """Context manager for database connections."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def enqueue_job(
    command: str,
    max_retries: int = 3,
    priority: int = 0,
    timeout: int = 300,
    run_at: Optional[datetime] = None,
) -> str:
    """Enqueue a new job. Returns job_id."""
    job_id = str(uuid.uuid4())

    if run_at is None:
        run_at = datetime.utcnow()

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO jobs (
                id, command, state, attempts, max_retries,
                priority, timeout, run_at, next_run_at
            )
            VALUES (?, ?, 'pending', 0, ?, ?, ?, ?, datetime('now'))
        """,
            (job_id, command, max_retries, priority, timeout, run_at),
        )
        conn.commit()

    return job_id


def fetch_and_claim_job() -> Optional[Dict]:
    """
    Atomically fetch + claim next pending job.
    Considers:
      - next_run_at
      - run_at
      - priority
    """

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None
    cursor = conn.cursor()

    try:
        cursor.execute("BEGIN IMMEDIATE")

        cursor.execute("""
            SELECT id, command, max_retries, timeout
            FROM jobs
            WHERE state = 'pending'
              AND next_run_at <= datetime('now')
              AND run_at <= datetime('now')
            ORDER BY priority DESC, created_at ASC
            LIMIT 1
        """)

        job = cursor.fetchone()
        if not job:
            conn.rollback()
            return None

        job_id = job["id"]

        cursor.execute("""
            UPDATE jobs
            SET state = 'processing', updated_at = datetime('now')
            WHERE id = ? AND state = 'pending'
        """, (job_id,))

        if cursor.rowcount == 1:
            conn.commit()
            return {
                "id": job["id"],
                "command": job["command"],
                "max_retries": job["max_retries"],
                "timeout": job["timeout"],
            }
        else:
            conn.rollback()
            return None

    finally:
        conn.close()


def mark_job_completed(job_id: str, stdout: str = "", stderr: str = "", duration: float = 0.0):
    """Mark job as completed + store output + duration."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE jobs
            SET state = 'completed',
                updated_at = datetime('now'),
                stdout = ?, stderr = ?, duration = ?
            WHERE id = ?
        """, (stdout[:1000], stderr[:1000], duration, job_id))
        conn.commit()


def handle_job_failure(job_id: str, stdout: str = "", stderr: str = "", duration: float = 0.0):
    """Retry with exponential backoff, or kill if over retry limit."""
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT attempts, max_retries
            FROM jobs
            WHERE id = ?
        """, (job_id,))

        row = cursor.fetchone()
        if not row:
            return

        attempts = row["attempts"]
        max_retries = row["max_retries"]
        new_attempts = attempts + 1

        if new_attempts >= max_retries:
            cursor.execute("""
                UPDATE jobs
                SET state = 'dead',
                    attempts = ?,
                    updated_at = datetime('now'),
                    stdout = ?, stderr = ?, duration = ?
                WHERE id = ?
            """, (new_attempts, stdout[:1000], stderr[:1000], duration, job_id))
        else:
            # backoff
            cursor.execute("SELECT value FROM config WHERE key = 'backoff_base'")
            backoff_base = int(cursor.fetchone()["value"])

            delay = backoff_base ** new_attempts
            next_run = datetime.utcnow() + timedelta(seconds=delay)

            cursor.execute("""
                UPDATE jobs
                SET state = 'pending',
                    attempts = ?,
                    next_run_at = ?,
                    updated_at = datetime('now'),
                    stdout = ?, stderr = ?, duration = ?
                WHERE id = ?
            """, (new_attempts, next_run, stdout[:1000], stderr[:1000], duration, job_id))

        conn.commit()


def handle_job_timeout(job_id: str):
    """Mark as timed-out + retry or DLQ."""
    timeout_msg = "Job execution timeout (>threshold)"

    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT attempts, max_retries
            FROM jobs
            WHERE id = ?
        """, (job_id,))
        row = cursor.fetchone()
        if not row:
            return

        new_attempts = row["attempts"] + 1
        max_retries = row["max_retries"]

        if new_attempts >= max_retries:
            cursor.execute("""
                UPDATE jobs
                SET state='dead',
                    attempts=?,
                    updated_at=datetime('now'),
                    stderr=?
                WHERE id=?
            """, (new_attempts, timeout_msg, job_id))
        else:
            cursor.execute("SELECT value FROM config WHERE key='backoff_base'")
            backoff_base = int(cursor.fetchone()["value"])
            delay = backoff_base ** new_attempts
            next_run = datetime.utcnow() + timedelta(seconds=delay)

            cursor.execute("""
                UPDATE jobs
                SET state='pending',
                    attempts=?,
                    next_run_at=?,
                    updated_at=datetime('now'),
                    stderr=?
                WHERE id=?
            """, (new_attempts, next_run, timeout_msg, job_id))

        conn.commit()


def get_job_stats() -> Dict:
    """Job state counts + success rate + avg duration."""
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT state, COUNT(*)
            FROM jobs
            GROUP BY state
        """)

        stats = {k: 0 for k in ("pending", "processing", "completed", "dead")}
        for row in cursor.fetchall():
            if row["state"] in stats:
                stats[row["state"]] = row["COUNT(*)"]

        cursor.execute("""
            SELECT AVG(duration), COUNT(*)
            FROM jobs
            WHERE state='completed'
        """)
        avg, count = cursor.fetchone()
        avg_duration = avg or 0.0
        completed_count = count or 0

        total = sum(stats.values())
        success_rate = (completed_count / total * 100) if total > 0 else 0.0

        stats["avg_duration"] = avg_duration
        stats["success_rate"] = success_rate
        return stats


def list_jobs(state: Optional[str] = None, limit: int = 100) -> List[Dict]:
    """List jobs optionally by state."""
    with get_db() as conn:
        cursor = conn.cursor()
        if state:
            cursor.execute("""
                SELECT *
                FROM jobs
                WHERE state = ?
                ORDER BY created_at DESC
                LIMIT ?
            """, (state, limit))
        else:
            cursor.execute("""
                SELECT *
                FROM jobs
                ORDER BY created_at DESC
                LIMIT ?
            """, (limit,))
        return [dict(row) for row in cursor.fetchall()]


def get_config(key: str, default: str = "") -> str:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM config WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row["value"] if row else default


def set_config(key: str, value: str):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT OR REPLACE INTO config (key, value) VALUES (?, ?)", (key, value)
        )
        conn.commit()


def retry_dlq_job(job_id: str) -> bool:
    """Retry a job in DLQ."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE jobs
            SET state='pending',
                attempts=0,
                next_run_at=datetime('now'),
                updated_at=datetime('now')
            WHERE id = ? AND state='dead'
        """, (job_id,))
        conn.commit()
        return cursor.rowcount == 1


def get_job_by_id(job_id: str) -> Optional[Dict]:
    """Get a single job by its ID."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_metrics() -> Dict:
    """Get global queue metrics."""
    stats = get_job_stats()
    total_processed = stats.get("completed", 0) + stats.get("dead", 0)
    successful_jobs = stats.get("completed", 0)
    success_rate = (successful_jobs / total_processed * 100) if total_processed > 0 else 0.0

    return {
        "total_processed": total_processed,
        "successful_jobs": successful_jobs,
        "success_rate": success_rate,
        "avg_execution_time": stats.get("avg_duration", 0.0),
        "dlq_count": stats.get("dead", 0),
    }
