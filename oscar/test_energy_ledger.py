import tempfile
import unittest
from pathlib import Path

from energy_ledger import (
    DAY_MS, EnergyLedger, EnergyRecordRejected,
    ONE_GW_AVERAGE_JOULES_PER_DAY,
)


class EnergyLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.path = Path(self.tmp.name) / "energy.sqlite3"
        self.ledger = EnergyLedger(self.path, clock_ms=self.clock)

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def test_meter_reported_and_estimated_energy_remain_separate(self):
        self.ledger.record(
            flow="consumed", source="battery", joules=120,
            duration_ms=60_000, measurement_type="meter_reported",
            meter_id="inline-meter-01", provenance="bench meter reading",
        )
        self.ledger.record(
            flow="consumed", source="battery", joules=80,
            duration_ms=60_000, measurement_type="estimated",
            provenance="software estimate from task model",
        )
        summary = self.ledger.daily_summary()
        self.assertEqual(summary["consumed"]["meter_reported_joules"], 120)
        self.assertEqual(summary["consumed"]["estimated_joules"], 80)
        self.assertEqual(summary["meter_reported_net_joules"], -120)
        self.assertEqual(summary["estimated_net_joules"], -80)

    def test_harvest_and_consumption_are_accounted_as_distinct_flows(self):
        self.ledger.record(
            flow="harvested", source="induction_harvest", joules=50,
            duration_ms=10_000, measurement_type="meter_reported",
            meter_id="dc-meter", provenance="measured at storage input",
        )
        self.ledger.record(
            flow="consumed", source="battery", joules=30,
            duration_ms=10_000, measurement_type="meter_reported",
            meter_id="dc-meter", provenance="measured at device input",
        )
        summary = self.ledger.daily_summary()
        self.assertEqual(summary["meter_reported_net_joules"], 20)

    def test_records_persist_across_restart(self):
        self.ledger.record(
            flow="consumed", source="grid", joules=5, duration_ms=1000,
            measurement_type="estimated", provenance="test estimate",
        )
        self.ledger.close()
        self.ledger = EnergyLedger(self.path, clock_ms=self.clock)
        self.assertEqual(
            self.ledger.daily_summary()["consumed"]["estimated_joules"], 5
        )

    def test_utc_day_boundary_is_respected(self):
        self.ledger.record(
            flow="consumed", source="battery", joules=7, duration_ms=1000,
            measurement_type="estimated", provenance="before midnight",
            recorded_at_ms=(self.now // DAY_MS) * DAY_MS - 1,
        )
        self.assertEqual(
            self.ledger.daily_summary()["consumed"]["estimated_joules"], 0
        )

    def test_meter_claim_requires_meter_identity_and_estimate_cannot_claim_one(self):
        with self.assertRaises(EnergyRecordRejected):
            self.ledger.record(
                flow="consumed", source="battery", joules=1, duration_ms=1,
                measurement_type="meter_reported", provenance="missing meter",
            )
        with self.assertRaises(EnergyRecordRejected):
            self.ledger.record(
                flow="consumed", source="battery", joules=1, duration_ms=1,
                measurement_type="estimated", provenance="estimate",
                meter_id="fake-meter",
            )

    def test_invalid_values_fail_closed(self):
        for kwargs in (
            {"flow": "free-energy", "source": "other"},
            {"flow": "consumed", "source": "unknown"},
            {"flow": "consumed", "source": "battery", "joules": 0},
            {"flow": "consumed", "source": "battery", "duration_ms": 0},
        ):
            args = {
                "flow": "consumed", "source": "battery", "joules": 1,
                "duration_ms": 1000, "measurement_type": "estimated",
                "provenance": "test",
            }
            args.update(kwargs)
            with self.assertRaises(EnergyRecordRejected):
                self.ledger.record(**args)

    def test_one_gigawatt_average_is_converted_to_daily_energy(self):
        self.assertEqual(ONE_GIGAWATT_AVERAGE_TARGET(), 86_400_000_000_000)


def ONE_GIGAWATT_AVERAGE_TARGET():
    return ONE_GIGAWATT_AVERAGE_TARGET_JOULES_PER_DAY


if __name__ == "__main__":
    unittest.main()
