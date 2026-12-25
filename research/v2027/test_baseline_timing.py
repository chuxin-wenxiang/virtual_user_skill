"""Synthetic boundaries for observed first-use times and hypothetical schedules."""
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import baseline_timing as bt


def sample():
    return dict(subject="private-example", industry="domestic_hotel", has_text=True,
                at="2025-06-09T18:00:00+08:00", before="2025-06-10T10:00:00+08:00",
                event_at="2025-06-10T08:30:00+08:00", basis="verified_record",
                available_at="2025-06-10T06:00:00+08:00")


def batch(*rows):
    return dict(format=bt.FORMAT, synthetic=True, windows=list(rows))


class Timing(unittest.TestCase):
    def test_demo_distinguishes_later_availability_from_no_provenance(self):
        out = bt.demo()
        signals = out["observed"]
        self.assertEqual(signals["baseline_not_before_event"]["windows"], 1)
        self.assertEqual(signals["unknown"]["windows"], 1)
        self.assertEqual(signals["unresolved_event_order"]["people"], 1)
        self.assertEqual(signals["known_in_time_with_text"]["people"], 1)
        self.assertFalse(out["classifies_change"])
        self.assertEqual(out["model_calls"], 0)

    def test_equal_cutoff_is_late_and_equal_event_is_not_before_it(self):
        s = sample()
        for t, late, earlier in ((s["at"], 0, 1), (s["event_at"], 0, 0), (s["before"], 1, 0),
                                  ("2025-06-10T03:00:00Z", 1, 0)):
            x = bt.summarize(batch(dict(s, available_at=t)))["observed"]
            self.assertEqual(x["late"]["windows"], late)
            self.assertEqual(x["baseline_before_event"]["windows"], earlier)
            self.assertEqual(x["baseline_not_before_event"]["people"], 1-earlier)
            self.assertEqual(x["known_in_time_with_text"]["people"], 1-late)

    def test_hypotheses_never_supply_missing_clocks(self):
        s = dict(sample(), basis="unknown", available_at=None)
        x = bt.summarize(batch(s))
        y = bt.summarize(batch(sample()))
        name = "hypothetical_next_day_hours_utc_plus_8"
        self.assertEqual(x[name], y[name])
        self.assertEqual(x[name]["06"]["in_time_with_text"]["windows"], 1)
        self.assertEqual(x[name]["10"]["in_time_with_text"]["windows"], 0)
        self.assertEqual(x["observed"]["known_in_time"]["windows"], 0)
        self.assertEqual(x["observed"]["late"]["windows"], 0)

    def test_date_windows_include_only_strictly_earlier_refreshes(self):
        s = dict(sample(), before="2025-06-12T06:00:00+08:00")
        name = "hypothetical_next_day_hours_utc_plus_8"
        x = bt.summarize(batch(s))[name]
        self.assertEqual(x["06"]["room_for_next_date"]["people"], 1)
        self.assertEqual(x["06"]["room_for_two_dates"]["people"], 0)
        self.assertEqual(x["05"]["room_for_two_dates"]["people"], 1)
        y = bt.summarize(batch(dict(s, has_text=False)))[name]["05"]
        self.assertEqual(y["in_time"]["windows"], 1)
        for k in ("room_for_next_date", "room_for_two_dates", "in_time_with_text"):
            self.assertEqual(y[k]["windows"], 0)

    def test_utc_and_local_calendar_and_same_day(self):
        local = dict(sample(), at="2025-06-10T00:01:00+08:00", event_at=None)
        utc = dict(local, at="2025-06-09T16:01:00Z")
        x = bt.summarize(batch(local))
        self.assertEqual(x, bt.summarize(batch(utc)))
        self.assertEqual(x["observed"]["same_date_with_text"]["windows"], 1)
        self.assertEqual(x["observed"]["event_clock"]["windows"], 0)
        for v in x["hypothetical_next_day_hours_utc_plus_8"].values():
            self.assertEqual(v["in_time"]["windows"], 0)

    def test_duplicates_or_conflicting_clocks_are_rejected(self):
        s = sample()
        with self.assertRaises(bt.au.InputError):
            bt.summarize(batch(s, dict(s, before="2025-06-10T02:00:00Z")))
        t = dict(s, before="2025-06-12T10:00:00+08:00")
        for other in (dict(t, available_at=s["at"]), dict(t, has_text=False),
                      dict(t, basis="unknown", available_at=None)):
            with self.assertRaises(bt.au.InputError):
                bt.summarize(batch(s, other))
        original = batch(s, t)
        saved = deepcopy(original)
        out = bt.summarize(original)
        self.assertEqual(saved, original)
        self.assertEqual((out["windows"], out["people"]), (2, 1))
        self.assertEqual(out["observed"]["known_in_time"], {"windows": 2, "people": 1})

    def test_rejects_row_content_and_imputed_dates(self):
        s = sample()
        for bad in (dict(text="not needed"), dict(outcome=0), dict(available_at=None),
                    dict(available_at="2025-06-09T17:59:59+08:00"), dict(basis="partition"),
                    dict(basis="unknown"), dict(event_at=s["before"]), dict(event_at=s["at"]),
                    dict(before=s["at"]), dict(subject="5e16"), dict(at="2025-06-09"),
                    dict(before="2025-06-10T10:00+08:00"), dict(industry="other"), dict(has_text=1)):
            with self.subTest(keys=list(bad)), self.assertRaises(bt.au.InputError):
                bt.summarize(batch(dict(s, **bad)))
        for invalid in (batch(), dict(batch(s), holdout={}), dict(batch(s), synthetic="true")):
            with self.assertRaises(bt.au.InputError):
                bt.summarize(invalid)

    def test_safe_cli(self):
        with TemporaryDirectory() as root:
            file = Path(root) / "private.json"
            for content in [batch(sample()), dict(batch(sample()), hidden="secret-invalid")]:
                file.write_text(json.dumps(content))
                log = StringIO()
                with redirect_stdout(log), redirect_stderr(log):
                    if "hidden" in content:
                        with self.assertRaises(SystemExit):
                            bt.main(["--manifest", str(file)])
                    else:
                        bt.main(["--manifest", str(file)])
                        self.assertEqual(json.loads(log.getvalue()), bt.summarize(content))
                for secret in ("private-example", "2025-06", "secret-invalid", "domestic_hotel", root):
                    self.assertNotIn(secret, log.getvalue())
