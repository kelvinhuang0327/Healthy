from __future__ import annotations

from enum import StrEnum


class RecordCollection(StrEnum):
    """Record types that can be voided, named like their API paths."""

    METRICS = "metrics"
    SYMPTOMS = "symptoms"
    REPORTS = "reports"
