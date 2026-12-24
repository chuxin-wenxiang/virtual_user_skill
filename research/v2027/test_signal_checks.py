"""Synthetic counterexamples for retrospective checks. No archive or model."""
from itertools import product
import json
import math
import unittest

import signal_checks as sc


P, M, D = "promoter", "passive", "detractor"


def history(person, scores=(10, 10), outcome=P, indices=None, quotes=(0, 0)):
    return dict(person=person, scores=scores, outcome=outcome,
                selected=list(range(len(scores))) if indices is None else indices,
                quotes=quotes[0], selected_quotes=quotes[1])


class History(unittest.TestCase):
    def test_equal_histories_can_end_differently(self):
        r = sc.blind_spots([history("private1"), history("private2", outcome=M),
                             history("private3", outcome=D), history("private4", (10, 9), M)])
        self.assertEqual(r["groups"]["missed_departures"]["people"], 3)
        self.assertEqual(r["groups"]["missed_departures"]["all_tens_no_quotes"], 2)
        self.assertEqual(r["groups"]["missed_departures"]["last_two_ten_to_nine"], 1)
        self.assertEqual(r["missed_with_complete_sequence"], 3)
        self.assertEqual(r["missed_with_same_scores_stable_peer"], 2)
        self.assertNotIn("private", json.dumps(r))

    def test_clipping_can_create_or_hide_a_transition(self):
        r = sc.blind_spots([history("A", (10, 0, 10), M, [0, 2], (3, 0)),
                             history("B", (0, None, 10), D, [0, 2], (2, 1)),
                             history("C", (10, 10, 0), P, [0, 1])])
        all_rows = r["groups"]["all"]
        self.assertEqual(all_rows["omitted_points"], 3)
        self.assertEqual(all_rows["omitted_latest"], 1)
        self.assertEqual(all_rows["omitted_quotes"], 4)
        self.assertEqual(all_rows["quotes_lost_entirely"], 1)
        self.assertEqual(all_rows["additional_switched_history"], 2)
        self.assertEqual(all_rows["apparent_switch_only_in_excerpt"], 1)
        self.assertEqual(r["groups"]["missed_departures"]["people"], 1)

    def test_missing_and_empty_not_high(self):
        r = sc.blind_spots([history("A", (10, None)), history("B", ()),
                             history("C", (None, 10), M), history("D", (10,), M)])
        self.assertEqual(r["groups"]["all"]["selected_last_unknown"], 2)
        self.assertEqual(r["groups"]["missed_departures"]["people"], 2)
        self.assertEqual(r["missed_with_complete_sequence"], 0)
        self.assertEqual(r["groups"]["all"]["all_tens"], 0)
        self.assertEqual(sc.blind_spots([history("A")])["groups"]["departures"], {"people": 0})

    def test_invalid_rows(self):
        good = history("X")
        bad = [history("X", (v, 9)) for v in (True, 11, -1, "8", 0.0)]
        for k, v in (("selected", [1, 0]), ("selected", [0, 0]), ("selected", [False]),
                     ("selected", [2]), ("quotes", -1), ("selected_quotes", 1),
                     ("person", " "), ("outcome", "unknown")):
            bad.append(dict(good, **{k: v}))
        for rows in [[], [good, good]] + [[v] for v in bad]:
            with self.assertRaises(ValueError):
                sc.blind_spots(rows)


class PairTests(unittest.TestCase):
    def check(self, x, y, *other):
        values = {"A": x, "B": -y if y is not None else None, **dict(enumerate(other))}
        groups = dict.fromkeys(values, "private")
        groups["exclude"] = "different"

        def margin(h, left, right):
            self.assertEqual({left, right}, {"A", "B"})
            v = values[h]
            return v if v is None or left == "A" else -v

        r = sc.common_preference([("A", "B")], groups, margin)
        self.assertEqual(r, sc.common_preference([("B", "A")], groups, margin))
        self.assertNotIn("private", json.dumps(r))
        return r

    def test_remove_common_tendency_without_changing_swap_win(self):
        r = self.check(.8, -.2, .5, .5)
        self.assertEqual((r["both_prefer_one_target"], r["same_as_peer_preference"]), (1, 1))
        self.assertEqual((r["raw_both"], r["adjusted_both"], r["gained_both"]), (0, 1, 1))
        self.assertEqual((r["raw_person_score"], r["adjusted_person_score"]), (.5, 1))
        self.assertEqual(r["swap_wins"], 1)
        r = self.check(.8, .2, 1., 1.)
        self.assertEqual((r["raw_both"], r["adjusted_both"], r["lost_both"]), (1, 0, 1))
        self.assertEqual(r["swap_wins"], 1)
        self.assertEqual(self.check(.3, -.2, -.1, -.4)["opposite_to_peer_preference"], 1)

    def test_ties_keep_half_credit(self):
        r = self.check(.25, -.25, .25, .25)
        self.assertEqual(r["adjusted_person_score"], .5)
        self.assertEqual(r["adjusted_both"], 0)
        self.assertEqual(self.check(1, -1, -.5, .5)["peer_preference_tied"], 1)
        self.assertEqual(self.check(1e-7, 2e-7, 0, 0)["raw_person_score"], .5)

    def test_exclusions_and_unscorable_data(self):
        for other in [(), (1,), (None, .2), (None, None)]:
            r = self.check(1, -1, *other)
            self.assertEqual(r["insufficient_peers"], 1)
            self.assertIsNone(r["adjusted_person_score"])
        r = self.check(None, .2, 1, 2)
        self.assertEqual((r["planned_pairs"], r["pairs"], r["missing_pair"]), (1, 0, 1))

    def test_malformed_or_inconsistent_pairs(self):
        groups = {"A": 1, "B": 1, "C": 2, "D": 1}
        for pairs in ([], [("A", "A")], [("A", "B"), ("B", "D")], [("A", "C")],
                      [("A", "Z")], [("A",)], ["AB"]):
            with self.assertRaises(ValueError):
                sc.common_preference(pairs, groups, lambda *_: .5)
        for value in (True, 3, float("nan"), math.inf, "0"):
            with self.assertRaises(ValueError):
                self.check(.25, -.5, value, 1, 1)

    def test_all_repeated_sign_combinations(self):
        for n in (2, 3):
            options = list(product((1, -1, 0, None), repeat=n))
            pairs = list(product(options, repeat=2))
            r = sc.repeated_matches(pairs)
            self.assertEqual(r["people"], len(pairs)*2)
            self.assertEqual(r["by_person"]["always_self"], len(options)*2)
            self.assertEqual(r["by_person"]["always_peer"], len(options)*2)
            self.assertEqual(r["by_pair"]["both_always_self"], 1)
            self.assertEqual(r["by_pair"]["both_always_peer"], 1)
            self.assertEqual(r["by_pair"]["same_target_every_time"], 2)
            self.assertEqual(r["by_pair"]["unresolved"], len(pairs)-4**n)
            self.assertEqual(r["missing_positions"], n*len(pairs)//2)
            self.assertEqual(r["tied_positions"], r["missing_positions"])

    def test_no_consistency_from_one_or_missing_attempt(self):
        r = sc.repeated_matches([([.2, 0, .2], [1, 1, None]), ([1, 1, 1], [-1, -1, -1])])
        self.assertEqual(r["by_person"]["unresolved"], 2)
        self.assertEqual(r["by_pair"]["unresolved"], 1)
        self.assertEqual(r["by_pair"]["same_target_every_time"], 1)
        for pairs in ([], [([1], [1])], [([1, 1], [1, 1, 1])], [([1, 1],)], [(1, 1)],
                      [([1, 1], [1, math.nan])], [([1, 1], [1, 1]), ([1, 1, 1], [1, 1, 1])]):
            with self.assertRaises(ValueError):
                sc.repeated_matches(pairs)


if __name__ == "__main__":
    unittest.main()
