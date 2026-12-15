"""Thread-safe background job store for download and processing progress."""

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional


@dataclass
class JobState:
    job_id: str
    kind: str
    status: str = "queued"  # queued | running | done | auth_required | error
    progress: float = 0.0
    message: str = "در صف اجرا..."
    downloaded_bytes: int = 0
    total_bytes: int = 0
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "status": self.status,
            "progress": round(self.progress, 1),
            "message": self.message,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "result": self.result,
            "error": self.error,
            "extra": self.extra,
        }


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, JobState] = {}

    def create(self, kind: str, message: str = "شروع عملیات...") -> JobState:
        job_id = uuid.uuid4().hex[:12]
        job = JobState(job_id=job_id, kind=kind, status="running", message=message)
        with self._lock:
            self._jobs[job_id] = job
        return job

    def get(self, job_id: str) -> Optional[JobState]:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **kwargs: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            for key, value in kwargs.items():
                if hasattr(job, key):
                    setattr(job, key, value)
            job.updated_at = time.time()

    def run_in_background(self, job_id: str, target: Callable[[], None]) -> None:
        thread = threading.Thread(target=target, daemon=True, name=f"job-{job_id}")
        thread.start()
