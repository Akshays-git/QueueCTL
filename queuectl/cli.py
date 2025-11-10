"""
queuectl/cli.py
Updated CLI:
 ✅ priority, timeout, run_at
 ✅ job detail
 ✅ metrics reporting
 ✅ DLQ management
 ✅ worker management
"""

import click
import os
import signal
import time
import multiprocessing
from datetime import datetime
from tabulate import tabulate

from .database import (
    init_db,
    enqueue_job,
    get_job_stats,
    list_jobs,
    get_config,
    set_config,
    retry_dlq_job,
    get_job_by_id,
    get_metrics,
)
from .worker import worker_loop


@click.group()
def cli():
    """QueueCTL - Distributed Job Queue Management System"""
    pass


# ============================================================================
# INIT
# ============================================================================
@cli.command()
def init():
    """Initialize database schema."""
    try:
        init_db()
        click.echo(click.style("✓ Database initialized", fg="green"))
    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


# ============================================================================
# ENQUEUE
# ============================================================================
@cli.command()
@click.argument("command")
@click.option("--max-retries", default=3, type=int, help="Max retry attempts")
@click.option("--priority", default=0, type=int, help="Job priority")
@click.option("--timeout", default=300, type=int, help="Timeout in seconds")
@click.option("--run-at", default=None, type=str, help="Run at (ISO datetime)")
def enqueue(command, max_retries, priority, timeout, run_at):
    """Enqueue a job."""
    try:
        run_at_dt = None
        if run_at:
            try:
                run_at_dt = datetime.fromisoformat(run_at)
            except ValueError:
                click.echo(
                    click.style(
                        "✗ Invalid datetime format. Use ISO (e.g. 2025-11-10T15:30:00)",
                        fg="red",
                    )
                )
                return

        job_id = enqueue_job(command, max_retries, priority, timeout, run_at_dt)
        click.echo(click.style(f"✓ Enqueued: {job_id}", fg="green"))
        click.echo(f"  Priority: {priority}  Timeout: {timeout}s  Retries: {max_retries}")
        if run_at_dt:
            click.echo(f"  Scheduled @ {run_at_dt}")

    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


# ============================================================================
# STATUS
# ============================================================================
@cli.command()
def status():
    """Show job status summary."""
    try:
        stats = get_job_stats()

        click.echo(click.style("\nQueue Status", fg="cyan", bold=True))
        click.echo("─" * 40)

        for s in ["pending", "processing", "completed", "dead"]:
            count = stats.get(s, 0)
            color = (
                "green" if s == "completed"
                else "red" if s == "dead"
                else "yellow" if s == "processing"
                else "white"
            )
            click.echo(click.style(f"{s:12} : {count}", fg=color))

        click.echo("─" * 40)

        if "avg_duration" in stats:
            click.echo(
                click.style(f"Avg Duration : {stats['avg_duration']:.2f}s", fg="yellow")
            )
            click.echo(
                click.style(f"Success Rate : {stats['success_rate']:.1f}%", fg="yellow")
            )

        total = sum(stats.get(s, 0) for s in ["pending", "processing", "completed", "dead"])
        click.echo(f"Total        : {total}")

        # Active workers
        if os.path.exists(".pidfile"):
            with open(".pidfile") as f:
                pids = [line.strip() for line in f if line.strip()]
            click.echo(click.style(f"Active workers: {len(pids)} ({', '.join(pids)})", fg="cyan"))
        else:
            click.echo(click.style("Active workers: 0", fg="cyan"))

        click.echo("")

    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


# ============================================================================
# LIST JOBS
# ============================================================================
@cli.command("list")
@click.option(
    "--state",
    type=click.Choice(["pending", "processing", "completed", "dead"]),
    default=None,
)
def list_cmd(state):
    """List jobs."""
    try:
        jobs = list_jobs(state)
        if not jobs:
            click.echo(click.style("No jobs found", fg="yellow"))
            return

        headers = ["ID", "State", "Priority", "Attempts", "Timeout", "Duration"]
        rows = []

        for job in jobs:
            attempts = f"{job['attempts']}/{job['max_retries']}"
            rows.append(
                [
                    job["id"][:8],
                    job["state"],
                    job.get("priority", 0),
                    attempts,
                    f"{job.get('timeout', 300)}s",
                    f"{job.get('duration', 0):.2f}s",
                ]
            )

        click.echo("\n" + tabulate(rows, headers=headers, tablefmt="grid"))
        click.echo(f"\nTotal: {len(jobs)}\n")

    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


# ============================================================================
# DEAD LETTER QUEUE
# ============================================================================
@cli.group()
def dlq():
    """Dead Letter Queue commands"""
    pass


@dlq.command("list")
def dlq_list():
    """List DLQ jobs."""
    try:
        jobs = list_jobs("dead")
        if not jobs:
            click.echo(click.style("DLQ empty", fg="green"))
            return

        headers = ["ID", "Attempts", "Timeout", "Duration", "Error"]
        rows = []
        for j in jobs:
            err = (j["stderr"][:25] + "...") if j.get("stderr") else "Unknown"
            rows.append(
                [
                    j["id"][:8],
                    j["attempts"],
                    f"{j.get('timeout', 300)}s",
                    f"{j.get('duration', 0):.2f}s",
                    err,
                ]
            )

        click.echo("\n" + tabulate(rows, headers=headers, tablefmt="grid"))
        click.echo(f"\nTotal: {len(jobs)}\n")

    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


@dlq.command("retry")
@click.argument("job_id")
def dlq_retry(job_id):
    """Retry DLQ job."""
    try:
        if retry_dlq_job(job_id):
            click.echo(click.style(f"✓ Job {job_id[:8]} reset to pending", fg="green"))
        else:
            click.echo(click.style("✗ Not found / not in DLQ", fg="red"))
    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


# ============================================================================
# WORKERS
# ============================================================================
@cli.group()
def worker():
    """Worker commands."""
    pass


@worker.command("start")
@click.option("--count", default=1, type=int)
def worker_start(count):
    """Start workers."""
    try:
        if count < 1:
            click.echo(click.style("count ≥ 1 required", fg="red"))
            return

        shutdown_event = multiprocessing.Event()
        procs = []

        click.echo(click.style(f"Starting {count} workers...", fg="cyan"))

        for _ in range(count):
            p = multiprocessing.Process(target=worker_loop, args=(shutdown_event,))
            p.start()
            procs.append(p)

        with open(".pidfile", "w") as f:
            for p in procs:
                f.write(f"{p.pid}\n")

        click.echo(click.style("Workers running — Ctrl+C to stop", fg="yellow"))

        try:
            for p in procs:
                p.join()
        except KeyboardInterrupt:
            click.echo(click.style("\nStopping workers...", fg="yellow"))
            shutdown_event.set()
            for p in procs:
                p.join(timeout=10)
                if p.is_alive():
                    p.terminate()
            if os.path.exists(".pidfile"):
                os.remove(".pidfile")
            click.echo(click.style("✓ Stopped", fg="green"))

    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


@worker.command("stop")
def worker_stop():
    """Stop workers."""
    try:
        if not os.path.exists(".pidfile"):
            click.echo(click.style("No workers running", fg="yellow"))
            return

        with open(".pidfile") as f:
            pids = [int(x.strip()) for x in f if x.strip()]

        click.echo(click.style(f"Stopping {len(pids)} workers...", fg="yellow"))

        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

        time.sleep(2)
        os.remove(".pidfile")
        click.echo(click.style("✓ Workers stopped", fg="green"))

    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


# ============================================================================
# CONFIG
# ============================================================================
@cli.group()
def config():
    """Config mgmt."""
    pass


@config.command("set")
@click.argument("key")
@click.argument("value")
def config_set_cmd(key, value):
    try:
        set_config(key, value)
        click.echo(click.style(f"✓ Set {key} = {value}", fg="green"))
    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


@config.command("get")
@click.argument("key")
def config_get_cmd(key):
    try:
        value = get_config(key)
        if not value:
            click.echo(click.style("Key not found", fg="yellow"))
        else:
            click.echo(f"{key} = {value}")
    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


# ============================================================================
# JOB DETAILS / METRICS
# ============================================================================
@cli.command("detail")
@click.argument("job_id")
def job_detail(job_id):
    """Show job details."""
    try:
        job = get_job_by_id(job_id)
        if not job:
            click.echo(click.style("Job not found", fg="red"))
            return

        click.echo("\n" + click.style("Job Details", fg="cyan", bold=True))
        click.echo("─" * 70)
        for k in [
            "id", "command", "state", "priority", "attempts",
            "max_retries", "timeout", "duration", "created_at",
            "updated_at", "next_run_at", "run_at"
        ]:
            if k in job:
                click.echo(f"{k:12}: {job.get(k)}")

        if job.get("stdout"):
            click.echo("\nStdout:")
            click.echo(job["stdout"])

        if job.get("stderr"):
            click.echo("\nStderr:")
            click.echo(job["stderr"])

        click.echo("─" * 70 + "\n")

    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


@cli.command("metrics")
def show_metrics():
    """Show global metrics."""
    try:
        m = get_metrics()

        click.echo("\n" + click.style("QueueMetrics", fg="cyan", bold=True))
        click.echo("─" * 50)
        click.echo(f"Total Processed  : {m['total_processed']}")
        click.echo(f"Successful Jobs  : {m['successful_jobs']}")
        click.echo(f"Success Rate     : {m['success_rate']:.1f}%")
        click.echo(f"Avg Exec Time    : {m['avg_execution_time']:.2f}s")
        click.echo(f"DLQ Count        : {m['dlq_count']}")
        click.echo("─" * 50 + "\n")

    except Exception as e:
        click.echo(click.style(f"✗ Error: {e}", fg="red"))


if __name__ == "__main__":
    cli()
