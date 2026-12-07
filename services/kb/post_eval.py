"""Bound one post-ingestion evaluation per KB worker and coalesce overlapping requests."""

import logging
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Literal

from shared.report_files import publish
from shared.schemas.drift import Cohort, DriftReport, Identity

logger = logging.getLogger("ideaxis.kb")


class PostIngestionEvaluation:
    def __init__(
        self,
        reports: Path,
        baselines: Path,
        queries: Path,
        timeout: int,
        stale_days: int,
        database_url: str | None = None,
        min_similarity: float = 0.55,
        *,
        runtime_search: str | None = None,
        internal_token: str | None = None,
    ) -> None:
        self.reports = reports
        self.baselines = baselines
        self.queries = queries
        self.timeout = timeout
        self.stale_days = stale_days
        self.database_url = database_url
        self.min_similarity = min_similarity
        self.runtime_search = runtime_search
        self._internal_token = internal_token
        self._lock = Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kb-evaluation")
        self._active = False

    def trigger(self) -> Literal["queued", "coalesced", "unavailable"]:
        with self._lock:
            if self._active:
                return "coalesced"
            self._active = True
            try:
                self._executor.submit(self._run)
            except RuntimeError:
                self._active = False
                logger.warning("evaluation_queue_unavailable")
                return "unavailable"
            return "queued"

    def close(self) -> None:
        self._executor.shutdown(wait=False)

    def _run(self) -> None:
        error: Literal["evaluator_timeout", "evaluator_failed"] | None = None
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "services.kb.drift_eval",
                    "--reports",
                    str(self.reports),
                    "--baselines",
                    str(self.baselines),
                    "--queries",
                    str(self.queries),
                    "--trigger",
                    "ingestion",
                    "--stale-days",
                    str(self.stale_days),
                    "--measure-only",
                    "--min-similarity",
                    str(self.min_similarity),
                    *(["--runtime-search", self.runtime_search] if self.runtime_search else []),
                ],
                env={
                    **os.environ,
                    "HF_HUB_OFFLINE": "1",
                    **(
                        {"IDEAXIS_KB_INTERNAL_TOKEN": self._internal_token}
                        if self._internal_token
                        else {}
                    ),
                    **({"IDEAXIS_KB_DATABASE_URL": self.database_url} if self.database_url else {}),
                },
                timeout=self.timeout,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if result.returncode not in (0, 1, 3):
                error = "evaluator_failed"
        except subprocess.TimeoutExpired:
            error = "evaluator_timeout"
        except OSError:
            error = "evaluator_failed"
        finally:
            try:
                if error:
                    logger.warning(error)
                    # A failed worker cannot overwrite another worker's completed aggregate reports.
                    publish(
                        self.reports / "ingestion-status.json",
                        DriftReport(
                            state="evaluation_failed",
                            measured_at=datetime.now(UTC),
                            identity=Identity(cohort=Cohort.CORPUS, backend="pgvector"),
                            trigger="ingestion",
                            error=error,
                        ),
                    )
            except (OSError, ValueError):
                logger.warning("evaluation_publication_failed")
            finally:
                with self._lock:
                    self._active = False
