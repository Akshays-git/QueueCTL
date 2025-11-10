"""
queuectl/models.py
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
import uuid


@dataclass
class Job:
    """Represents a job in the queue."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    command: str = ""
    state: str = "pending"                 # pending, processing, completed, dead
    attempts: int = 0
    max_retries: int = 3
    priority: int = 0                      # NEW: Higher priority jobs run first
    timeout: int = 300                     # NEW: Job timeout in seconds (default 5 min)
    run_at: datetime = field(default_factory=datetime.utcnow)    # NEW: When job should run
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    next_run_at: datetime = field(default_factory=datetime.utcnow)
    stdout: str = ""                       # NEW: Captured stdout result
    stderr: str = ""                       # NEW: Captured stderr result
    duration: float = 0.0                  # NEW: Job execution duration (seconds)

    def is_terminal(self) -> bool:
        """Whether the job is in a terminal state."""
        return self.state in ("completed", "dead")

    def should_retry(self) -> bool:
        """Whether the job can still be retried."""
        return self.attempts < self.max_retries and self.state == "failed"

    def is_ready_to_run(self) -> bool:
        """Whether job should be run now."""
        now = datetime.utcnow()
        return (
            self.state == "pending"
            and self.next_run_at <= now
            and self.run_at <= now
        )


@dataclass
class Config:
    """Represents global config in DB."""
    key: str
    value: str


@dataclass
class JobStats:
    """Statistics for job processing."""
    pending: int = 0
    processing: int = 0
    completed: int = 0
    dead: int = 0
    total_duration: float = 0.0        # NEW: Total execution time
    avg_duration: float = 0.0          # NEW: Average job time
    success_rate: float = 0.0          # NEW: Completed / Total

    def total(self) -> int:
        return self.pending + self.processing + self.completed + self.dead

    def __str__(self) -> str:
        return (
            f"pending={self.pending}, processing={self.processing}, "
            f"completed={self.completed}, dead={self.dead}, "
            f"avg_duration={self.avg_duration:.2f}s, "
            f"success_rate={self.success_rate:.1f}%"
        )
