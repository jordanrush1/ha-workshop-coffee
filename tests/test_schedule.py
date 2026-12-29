"""Unit tests for pure-Python Smartrr RRule schedule, working-day, and degas engine."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(
    0,
    str(Path(__file__).resolve().parent.parent / "custom_components" / "workshop_coffee"),
)

import schedule  # noqa: E402


class TestScheduleEngine(unittest.TestCase):
    def test_parse_rrule_fortnightly(self) -> None:
        raw = "DTSTART:20261201T090000Z\nRRULE:FREQ=WEEKLY;INTERVAL=2"
        parsed = schedule.parse_rrule_string(raw)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["freq"], "WEEKLY")
        self.assertEqual(parsed["interval"], 2)
        self.assertEqual(schedule.format_frequency_label(parsed), "Fortnightly")

    def test_daily_and_count_limit(self) -> None:
        parsed = schedule.parse_rrule_string("DTSTART:20261201T000000Z\nRRULE:FREQ=DAILY;INTERVAL=3;COUNT=4")
        occs = schedule.generate_rrule_occurrences(parsed, max_occurrences=20)
        self.assertEqual([o.date().isoformat() for o in occs], [
            "2026-12-01",
            "2026-12-04",
            "2026-12-07",
            "2026-12-10",
        ])

    def test_weekly_byday_and_until(self) -> None:
        parsed = schedule.parse_rrule_string(
            "DTSTART:20261201T000000Z\nRRULE:FREQ=WEEKLY;BYDAY=TU,FR;UNTIL=20261215T000000Z"
        )
        occs = schedule.generate_rrule_occurrences(parsed, max_occurrences=20)
        self.assertEqual([o.date().isoformat() for o in occs], [
            "2026-12-01",
            "2026-12-04",
            "2026-12-08",
            "2026-12-11",
            "2026-12-15",
        ])

    def test_monthly_and_bymonthday(self) -> None:
        parsed = schedule.parse_rrule_string("DTSTART:20260131T000000Z\nRRULE:FREQ=MONTHLY;INTERVAL=1")
        occs = schedule.generate_rrule_occurrences(parsed, max_occurrences=3)
        self.assertEqual([o.date().isoformat() for o in occs], [
            "2026-01-31",
            "2026-02-28",
            "2026-03-31",
        ])

        parsed_dom = schedule.parse_rrule_string(
            "DTSTART:20261201T000000Z\nRRULE:FREQ=MONTHLY;BYMONTHDAY=5,20"
        )
        occs_dom = schedule.generate_rrule_occurrences(parsed_dom, max_occurrences=4)
        self.assertEqual([o.date().isoformat() for o in occs_dom], [
            "2026-12-05",
            "2026-12-20",
            "2027-01-05",
            "2027-01-20",
        ])

    def test_working_day_dispatch_and_arrival(self) -> None:
        # Friday 2026-12-04 -> next working day Monday 2026-12-07
        friday = date(2026, 12, 4)
        dispatch = schedule.next_working_day(friday)
        self.assertEqual(dispatch, date(2026, 12, 7))
        arrival = schedule.add_working_days(dispatch, 2)
        self.assertEqual(arrival, date(2026, 12, 9))

        # Saturday -> Monday
        saturday = date(2026, 12, 5)
        self.assertEqual(schedule.next_working_day(saturday), date(2026, 12, 7))

    def test_project_with_skips(self) -> None:
        sched_json = {
            "deliveryRRuleString": "DTSTART:20261201T090000Z\nRRULE:FREQ=WEEKLY;INTERVAL=2",
            "skips": [
                None,
                {"userSkipped": True, "hiddenSkipped": False},
                None,
            ],
        }
        proj = schedule.project_subscription_schedule(
            sched_json,
            status="ACTIVE",
            horizon_days=60,
            today=date(2026, 12, 10),
        )
        # Occurrences: idx 0 = Dec 1 (past), idx 1 = Dec 15 (skipped), idx 2 = Dec 29 (scheduled)
        self.assertEqual(proj["frequency_label"], "Fortnightly")
        self.assertEqual(proj["upcoming_deliveries"][0]["billing_date"], "2026-12-15")
        self.assertEqual(proj["upcoming_deliveries"][0]["status"], "skipped")
        self.assertEqual(proj["upcoming_deliveries"][1]["billing_date"], "2026-12-29")
        self.assertEqual(proj["upcoming_deliveries"][1]["status"], "scheduled")
        self.assertEqual(proj["next_billing_date"], "2026-12-29")
        self.assertEqual(proj["next_dispatch_date"], "2026-12-30")

    def test_project_paused_with_unpause_date(self) -> None:
        sched_json = {
            "deliveryRRuleString": "DTSTART:20261201T090000Z\nRRULE:FREQ=WEEKLY;INTERVAL=2",
            "skips": [],
        }
        proj = schedule.project_subscription_schedule(
            sched_json,
            status="PAUSED",
            unpause_date="2027-01-10T00:00:00Z",
            horizon_days=60,
            today=date(2026, 12, 10),
        )
        self.assertEqual(proj["upcoming_deliveries"][0]["status"], "paused")
        self.assertEqual(proj["upcoming_deliveries"][1]["status"], "paused")
        self.assertEqual(proj["upcoming_deliveries"][2]["status"], "scheduled")
        self.assertEqual(proj["next_billing_date"], "2027-01-12")

    def test_degas_status(self) -> None:
        self.assertEqual(schedule.detect_roast_profile("Single Origin Espresso - Whole Bean"), "espresso")
        self.assertEqual(schedule.detect_roast_profile("Single Origin Filter - V60"), "filter")
        self.assertEqual(schedule.detect_roast_profile("House Blend", "filter"), "filter")

        resting = schedule.compute_degas_status(
            roast_date=date(2026, 12, 25),
            roast_profile="espresso",
            today=date(2026, 12, 29),
        )
        self.assertEqual(resting["state"], "resting")
        self.assertFalse(resting["ready_to_brew"])
        self.assertEqual(resting["days_until_ready"], 3)

        peak = schedule.compute_degas_status(
            roast_date=date(2026, 12, 20),
            roast_profile="filter",
            today=date(2026, 12, 29),
        )
        self.assertEqual(peak["state"], "peak")
        self.assertTrue(peak["ready_to_brew"])

        aging = schedule.compute_degas_status(
            roast_date=date(2026, 11, 15),
            roast_profile="espresso",
            today=date(2026, 12, 29),
        )
        self.assertEqual(aging["state"], "aging")
        self.assertTrue(aging["ready_to_brew"])


if __name__ == "__main__":
    unittest.main()
