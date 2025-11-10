"""
queuectl/worker.py
"""

import subprocess
import signal
import time
import os
from datetime import datetime
import shlex

from .database import (
    fetch_and_claim_job,
    mark_job_completed,
    handle_job_failure,
    handle_job_timeout,
)

shutdown_event = None


def set_shutdown_handler():
    """Set up signal handler for graceful shutdown."""
    global shutdown_event

    def signal_handler(signum, frame):
        print(f"\n[Worker {os.getpid()}] SIGTERM received, shutting down gracefully...")
        if shutdown_event:
            shutdown_event.set()

    signal.signal(signal.SIGTERM, signal_handler)


def parse_command(command: str) -> tuple[list | None, bool]:
    """
    Convert command string → subprocess arguments.
    ✅ Safe parsing using shlex
    ✅ Returns (args, is_safe)
    """
    try:
        args = shlex.split(command)
        if not args:
            return None, False
        return args, True
    except Exception:
        return None, False


def execute_job(job: dict) -> tuple:
    """
    Execute job with safety + timeout tracking.

    Returns:
        (success, stdout, stderr, duration)
    """
    start_time = datetime.utcnow()

    try:
        args, ok = parse_command(job["command"])
        if not ok or args is None:
            return False, "", "Invalid command format", 0.0

        timeout = job.get("timeout", 300)

        # Execute securely
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,     # security
        )

        success = result.returncode == 0
        stdout = result.stdout[:1000] if result.stdout else ""
        stderr = result.stderr[:1000] if result.stderr else ""
        duration = (datetime.utcnow() - start_time).total_seconds()

        return success, stdout, stderr, duration

    except subprocess.TimeoutExpired:
        duration = (datetime.utcnow() - start_time).total_seconds()
        return False, "", f"Job execution timeout (>{job.get('timeout', 300)}s)", duration

    except FileNotFoundError:
        duration = (datetime.utcnow() - start_time).total_seconds()
        return False, "", "Command not found", duration

    except Exception as e:
        duration = (datetime.utcnow() - start_time).total_seconds()
        return False, "", f"Exception: {str(e)}", duration


def worker_loop(shared_shutdown_event):
    """Main worker loop."""
    global shutdown_event
    shutdown_event = shared_shutdown_event

    set_shutdown_handler()

    worker_id = os.getpid()
    print(f"[Worker {worker_id}] Started")

    jobs_processed = 0
    jobs_successful = 0
    total_duration = 0.0

    while not shutdown_event.is_set():
        job = fetch_and_claim_job()
        if job is None:
            time.sleep(1)
            continue

        print(f'[Worker {worker_id}] Processing job {job["id"]}: {job["command"]}')

        success, stdout, stderr, duration = execute_job(job)

        jobs_processed += 1
        total_duration += duration

        if success:
            mark_job_completed(job["id"], stdout, stderr, duration)
            jobs_successful += 1
            print(f"[Worker {worker_id}] ✅ Job {job['id']} completed ({duration:.2f}s)")
        else:
            if "timeout" in stderr.lower():
                print(f"[Worker {worker_id}] ⏳ Job {job['id']} timed out — retrying...")
                handle_job_timeout(job["id"])
            else:
                print(f"[Worker {worker_id}] ❌ Job {job['id']} failed — scheduling retry")
                handle_job_failure(job["id"], stdout, stderr, duration)

    # Summary
    avg_duration = total_duration / jobs_processed if jobs_processed > 0 else 0.0
    success_rate = (jobs_successful / jobs_processed * 100) if jobs_processed > 0 else 0.0

    print(
        f"[Worker {worker_id}] Summary → "
        f"Processed: {jobs_processed}, "
        f"Success: {success_rate:.1f}%, "
        f"Avg Duration: {avg_duration:.2f}s"
    )

    print(f"[Worker {worker_id}] Shutdown complete")
