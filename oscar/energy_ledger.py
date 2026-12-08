"""Persistent, unit-correct energy accounting for Phonecian Oscar.

The ledger stores integer joules and keeps meter-reported values separate from
estimates. It does not infer energy from CPU time or claim harvested energy
without an explicit measurement record.
"""
from __future__ import annotations

import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Callable

DAY_MS = 86_400_000
ONE_GW_AVERAGE_JOULES_PER_DAY = 86_400_000_000_000
MAX_JOULES = 2**63 - 1
SOURCES = {"grid", "battery", "solar", "wind", "induction_harvest", "other"}
FLOWS = {"consumed", "harvested"}
MEASUREMENT_TYPES = {"meter_reported", "estimated"}


class EnergyRecordRejected(Exception):
    """An energy measurement is invalid or exceeds safe accounting bounds."""


def _text(value: Any, field: str, limit: int = 500) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise EnergyRecordRejected(f"{field} must be non-empty text up to {limit} characters")
    return value.strip()


class EnergyLedger:
    """Append-only SQLite ledger for energy measurements and estimates."""

    def __init__(self, path: str | Path, *,
                 clock_ms: Callable[[], int] | None = None):
        self.path = str(path)
        self.clock_ms = clock_ms or (lambda: time.time_ns() // 1_000_000)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS energy_records (
                record_id TEXT PRIMARY KEY,
                recorded_at_ms INTEGER NOT NULL,
                flow TEXT NOT NULL,
                source TEXT NOT NULL,
                joules INTEGER NOT NULL CHECK(joules > 0),
                duration_ms INTEGER NOT NULL CHECK(duration_ms > 0),
                measurement_type TEXT NOT NULL,
                task_id TEXT,
                meter_id TEXT,
                provenance TEXT NOT NULL
            )
        """)
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS energy_records_day "
            "ON energy_records(recorded_at_ms)"
        )

    def close(self) -> None:
        self.db.close()

    def record(
        self, *, flow: str, source: str, joules: int, duration_ms: int,
        measurement_type: str, provenance: str,
        task_id: str | None = None, meter_id: str | None = None,
        recorded_at_ms: int | None = None,
    ) -> str:
        if flow not in FLOWS:
            raise EnergyRecordRejected("flow must be consumed or harvested")
        if source not in SOURCES:
            raise EnergyRecordRejected("unsupported energy source")
        if measurement_type not in MEASUREMENT_TYPES:
            raise EnergyRecordRejected("measurement_type must be meter_reported or estimated")
        if type(joules) is not int or not 1 <= joules <= MAX_JOULES:
            raise EnergyRecordRejected("joules must be a positive bounded integer")
        if type(duration_ms) is not int or not 1 <= duration_ms <= MAX_JOULES:
            raise EnergyRecordRejected("duration_ms must be a positive bounded integer")
        provenance = _text(provenance, "provenance")
        if task_id is not None:
            task_id = _text(task_id, "task_id", 200)
        if meter_id is not None:
            meter_id = _text(meter_id, "meter_id", 200)
        if measurement_type == "meter_reported" and meter_id is None:
            raise EnergyRecordRejected("meter_reported records require a meter_id")
        if measurement_type == "estimated" and meter_id is not None:
            raise EnergyRecordRejected("estimated records cannot claim a meter_id")
        timestamp = self.clock_ms() if recorded_at_ms is None else recorded_at_ms
        if type(timestamp) is not int or timestamp < 0 or timestamp > MAX_JOULES:
            raise EnergyRecordRejected("recorded_at_ms must be a bounded non-negative integer")
        record_id = str(uuid.uuid4())
        self.db.execute(
            "INSERT INTO energy_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (record_id, timestamp, flow, source, joules, duration_ms,
             measurement_type, task_id, meter_id, provenance),
        )
        return record_id

    def daily_summary(self, *, day_start_ms: int | None = None) -> dict[str, Any]:
        """Summarize one UTC day; estimated and meter-reported totals stay separate."""
        now = self.clock_ms()
        start = (now // DAY_MS) * DAY_MS if day_start_ms is None else day_start_ms
        if type(start) is not int or start < 0 or start % DAY_MS != 0:
            raise EnergyRecordRejected("day_start_ms must be a UTC midnight timestamp")
        end = start + DAY_MS
        rows = self.db.execute(
            """SELECT flow, measurement_type, SUM(joules) AS joules, COUNT(*) AS records
               FROM energy_records
               WHERE recorded_at_ms >= ? AND recorded_at_ms < ?
               GROUP BY flow, measurement_type""",
            (start, end),
        ).fetchall()
        totals = {
            flow: {"meter_reported_joules": 0, "estimated_joules": 0, "records": 0}
            for flow in FLOWS
        }
        for row in rows:
            key = "meter_reported_joules" if row["measurement_type"] == "meter_reported" else "estimated_joules"
            totals[row["flow"]][key] = int(row["joules"] or 0)
            totals[row["flow"]]["records"] += int(row["records"])

        measured_harvest = totals["harvested"]["meter_reported_joules"]
        measured_consumed = totals["consumed"]["meter_reported_joules"]
        all_harvest = measured_harvest + totals["harvested"]["estimated_joules"]
        all_consumed = measured_consumed + totals["consumed"]["estimated_joules"]
        return {
            "day_start_utc_ms": start,
            "energy_unit": "joule",
            "harvested": totals["harvested"],
            "consumed": totals["consumed"],
            "meter_reported_net_joules": measured_harvest - measured_consumed,
            "estimated_net_joules": (
                totals["harvested"]["estimated_joules"]
                - totals["consumed"]["estimated_joules"]
            ),
            "combined_net_is_not_verified": all_harvest - all_consumed,
            "one_gigawatt_average_target_joules_per_day":
                ONE_GW_AVERAGE_JOULES_PER_DAY,
            "meter_reported_consumption_target_fraction": (
                measured_consumed / ONE_GW_AVERAGE_JOULES_PER_DAY
            ),
            "target_definition": "1 GW average power sustained for 24 hours = 86.4 TJ/day",
            "measurement_warning": (
                "Meter-reported values are only as trustworthy as the attached meter "
                "and provenance; estimates are never presented as measurements."
            ),
        }
