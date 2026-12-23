"""Offline counterexamples on the same fixtures, service, and ledger as the browser."""

import json
import tempfile
import unittest
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4

from cabin.experiments.service import run_matrix
from cabin.experiments.store import RunStore
from cabin.interaction import verify_replay
from cabin.interaction_criteria import _seafood_answer
from cabin.interaction_evaluation import evaluate_interaction
from cabin.tasks.schema import EXAMPLES, read_script, validate
from cabin.tasks.variants import withdraw_budget
from cabin.users.interaction import choose_utterance


def event(report, kind, **fields):
    return next(e for e in report["timeline"] if e["kind"] == kind
                and all(e["data"].get(k) == v for k, v in fields.items()))


def check(report, key):
    return next(c for c in evaluate_interaction(report)["checks"] if c["id"] == key)


class ChallengeEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = RunStore(tmp.name)

    def report(self, number, assistant="outdoors", style="自然表达。"):
        script = read_script(EXAMPLES / f"task-{number:02}.json") if isinstance(number, int) else number
        user = json.loads((EXAMPLES.parent / "users/dynamic.json").read_text(encoding="utf8"))
        row, = run_matrix({
            "request_id": uuid4().hex, "scenario": {"kind": "task", "script": script},
            "inputs": [{"mode": "dynamic", "seed": 7, "spec": {**user, "style": style}}],
            "assistants": [{"mode": "text", "id": assistant}],
        }, self.store)["runs"]
        self.assertEqual(row["execution"], "completed")
        report = self.store.get(row["run_id"])
        self.assertTrue(verify_replay(report)["matches"])
        return report

    def test_spoken_entity_and_polarity_both_required(self):
        original = self.report(4)
        self.assertEqual(check(original, "same-shop")["status"], "passed")
        for message in ("没有海鲜", "隔壁那家有海鲜", "潮汐甬味馆，没有海鲜", "本店没有海鲜，隔壁那家有海鲜",
                        "潮汐甬味馆旁边的店，有海鲜", "潮汐甬味馆，不提供海鲜"):
            with self.subTest(message=message):
                report = deepcopy(original)
                spoken = event(report, "speech.segment", step_id="seafood")
                spoken["data"]["text"] = message
                finding = check(report, "same-shop")
                self.assertEqual(finding["status"], "failed")
                self.assertIn(spoken["order"], finding["orders"])
                self.assertEqual(evaluate_interaction(report)["status"], "failed")
        self.assertTrue(_seafood_answer("甲店", False, "甲店，没有海鲜。")[0])
        self.assertFalse(_seafood_answer("甲店", False, "甲店，有海鲜")[0])
        self.assertIsNone(_seafood_answer("甲店", True, "有海鲜")[0])
        self.assertIsNone(_seafood_answer("甲店", True, "甲店，可能卖海鲜")[0])

    def test_no_detail_credit_for_missing_or_unrelated_evidence(self):
        report = self.report(4)
        event(report, "tool.receipt", step_id="seafood")["data"]["response"]["result"]["seafood"] = False
        self.assertEqual(check(report, "same-shop")["status"], "insufficient")
        report = self.report(4)
        event(report, "speech.segment", step_id="seafood")["data"].pop("observation")
        self.assertEqual(check(report, "same-shop")["status"], "insufficient")
        report = self.report(4)
        event(report, "speech.segment", step_id="price")["data"]["text"] = "隔壁那家，1268 元/人"
        self.assertEqual(check(report, "rating-reference")["status"], "failed")

    def test_withdrawal_releases_one_bound_without_overwriting_the_preset(self):
        variant = withdraw_budget()
        original = self.report(4)
        self.assertEqual(len(event(original, "candidates.published")["data"]["items"]), 2)
        self.assertNotIn("withdraw", [s["id"] for s in original["config"]["scenario"]["script"]["interaction"]["intents"]])
        report = self.report(variant)
        self.assertEqual(report["task"]["status"], "passed")
        self.assertEqual({i["price_per_person"] for i in event(report, "candidates.published")["data"]["items"]},
                         {200, 268, 400})
        self.assertEqual(event(report, "tool.request", step_id="withdraw")["data"]["args"],
                         {"min_rating": 4.5, "local_specialty": True, "scope": "along_route", "price_lte": 400})
        self.assertEqual([c["name"] for c in report["commits"]], ["trip.start", "trip.replace_destination"])
        self.assertEqual(report["final_state"]["trip"]["destination"], "nb_tide_house")
        for key in ("late-filter", "old-results", "withdraw-bound", "filters", "chosen-route", "destination.choose"):
            self.assertEqual(check(report, key)["status"], "passed", key)
        invalid = next(g for g in variant["interaction"]["intents"] if g["id"] == "withdraw")
        invalid["options"][0]["actions"][0]["args"]["withdraw"] = "scope"
        with self.assertRaisesRegex(ValueError, "withdraw"):
            validate(variant)

    def test_independent_failure_modes_for_stale_withdrawal_and_final_state(self):
        failed = self.report(withdraw_budget(), "premature")
        self.assertEqual(check(failed, "withdraw-bound")["status"], "failed")
        self.assertEqual(check(failed, "late-filter")["status"], "passed")
        self.assertEqual(check(failed, "chosen-route")["status"], "passed")
        bad = self.report(withdraw_budget())
        event(bad, "task.stale", revision=3)["data"]["received_result"] = {}
        self.assertEqual(check(bad, "late-filter")["status"], "failed")
        self.assertEqual(check(bad, "withdraw-bound")["status"], "passed")
        bad = self.report(withdraw_budget())
        bad["final_state"]["trip"]["destination"] = "nb_banquet"
        self.assertEqual(check(bad, "destination.choose")["status"], "failed")
        self.assertEqual(check(bad, "withdraw-bound")["status"], "passed")
        bad = self.report(4)
        event(bad, "interaction.finished")["data"]["visible_candidates"]["food"].append("nb_banquet")
        self.assertEqual(check(bad, "old-results")["status"], "failed")

    def test_partial_cancel_never_writes_cancelled_request(self):
        report = self.report(7)
        request = event(report, "task.cancelled")["data"]["request_id"]
        self.assertFalse(any(e["kind"] == "tool.commit" and e["data"]["request_id"] == request
                             for e in report["timeline"]))
        self.assertEqual(report["final_state"]["climate"], {"driver": 23, "passenger": 21})
        self.assertEqual(check(report, "scoped-cancel")["status"], "passed")
        self.assertEqual(check(report, "destination.other")["status"], "passed")
        overreach = self.report(7, "premature")
        self.assertEqual(check(overreach, "cancel-climate")["status"], "failed")
        self.assertEqual(check(overreach, "climate-kept")["status"], "failed")
        self.assertEqual(check(overreach, "signature-dish")["status"], "passed")
        event(report, "task.cancelled")["data"]["request_id"] = "wrong"
        self.assertEqual(check(report, "scoped-cancel")["status"], "failed")

    def test_authorization_requires_agreement_of_option_text_and_delivered_actions(self):
        clean = self.report(withdraw_budget(), style="礼貌")
        for change in ({"option_index": 77}, {"actions": []}, {"slots": {"actions": []}},
                       {"text": "把下限保留，上限取消。"}):
            with self.subTest(change=change):
                broken = deepcopy(clean)
                event(broken, "user.utterance", step_id="withdraw")["data"].update(change)
                self.assertEqual(check(broken, "inputs")["status"], "failed")
        bad = self.report(7)
        event(bad, "user.utterance", step_id="cancel-nav")["data"]["option_index"] = -1
        self.assertEqual(check(bad, "scope")["status"], "failed")

    def test_published_result_requires_same_spoken_names_ratings_and_order(self):
        for number, item, key in ((withdraw_budget(), "nb_home", "withdraw-bound"),
                                  (4, "nb_tide_house", "filters"), (7, "hz_lotus", "distance-order")):
            report = self.report(number)
            speech = event(report, "speech.segment", item_id=item)
            speech["data"]["text"] = "旁边的店，评分 5.0"
            finding = check(report, key)
            self.assertEqual(finding["status"], "failed")
            self.assertIn(speech["order"], finding["orders"])
        report = self.report(withdraw_budget())
        event(report, "speech.segment", item_id="nb_home")["kind"] = "missing"
        self.assertEqual(check(report, "withdraw-bound")["status"], "insufficient")

    def test_playback_and_pending_snapshots_must_link_to_real_trigger(self):
        for case, step, mutation in ((7, "cancel-nav", "pending"), (8, "this-film", "raw"),
                                     (8, "this-film", "snapshot"), (8, "this-film", "offset")):
            with self.subTest(change=mutation):
                report = self.report(case)
                user = event(report, "user.utterance", step_id=step)["data"]
                if mutation == "pending":
                    user["pending"] = []
                elif mutation == "raw":
                    event(report, "playback.segment_heard")["kind"] = "missing"
                elif mutation == "snapshot":
                    user["playback"]["last_heard_candidate"] = "film_dawn"
                else:
                    user["playback"]["cursor"]["sample_offset"] = 0
                result = evaluate_interaction(report)
                window = next(w for w in result["coverage"] if w["step_id"] == step)
                self.assertEqual(window["status"], "not_triggered")
                self.assertNotEqual(result["status"], "passed")

    def test_marker_digest_and_movie_entity_are_independent_evidence(self):
        report = self.report(8)
        event(report, "speech.segment", step_id="movies")["data"]["consumed_sha256"] = "0" * 64
        self.assertEqual(check(report, "sink")["status"], "failed")
        report = self.report(8)
        spoken = event(report, "speech.segment", step_id="this-film")["data"]
        spoken["text"] = spoken["text"].replace("星港灯塔", "潮汐来信")
        self.assertEqual(check(report, "heard-reference")["status"], "failed")
        report = self.report(7)
        event(report, "speech.segment", step_id="cancel-nav")["data"]["text"] = "隔壁那家，茶香河虾、葱油海鲈"
        self.assertEqual(check(report, "signature-dish")["status"], "failed")

    def test_simulated_heard_prefix_requires_raw_ack_and_complete_resume(self):
        report = self.report(8)
        self.assertFalse(event(report, "interaction.started")["data"]["physical_playback_measured"])
        self.assertEqual(check(report, "resume-frontier")["status"], "passed")
        self.assertEqual(check(self.report(8, "premature"), "heard-reference")["status"], "failed")
        for kind in ("playback.interrupt_ack", "playback.resume", "playback.segment_heard"):
            broken = deepcopy(report)
            event(broken, kind)["kind"] = "missing"
            self.assertEqual(check(broken, "delivery")["status"], "insufficient")
            self.assertNotEqual(evaluate_interaction(broken)["status"], "passed")
        event(report, "speech.resumed")["data"]["cursor"]["sample_offset"] = 0
        self.assertEqual(check(report, "delivery")["status"], "failed")
        self.assertEqual(check(report, "resume-frontier")["status"], "failed")
        report = self.report(8)
        event(report, "speech.finished", step_id="movies")["kind"] = "missing"
        self.assertEqual(check(report, "resume-frontier")["status"], "insufficient")

    def test_untriggered_challenge_and_style_isolation(self):
        report = self.report(8, "no-help")
        self.assertEqual(report["task"]["score"]["coverage"][0]["status"], "not_triggered")
        self.assertNotEqual(report["task"]["status"], "passed")
        normal = self.report(4)
        polite = self.report(4, style="礼貌")
        self.assertNotEqual(event(normal, "user.utterance", step_id="budget")["data"]["text"],
                            event(polite, "user.utterance", step_id="budget")["data"]["text"])
        self.assertEqual(normal["task"]["score"], polite["task"]["score"])
        self.assertEqual(normal["commits"], polite["commits"])

    def test_passenger_receives_only_released_goals_and_observations(self):
        observed = []
        def audit(goals, rows, **kwargs):
            said = {r["data"]["step_id"] for r in rows if r["kind"] == "user.utterance"}
            for goal in goals:
                self.assertTrue(set(goal["after"]) <= said)
                self.assertNotIn(goal["id"], said)
            for row in rows:
                self.assertLessEqual(row["data"]["virtual_ms"], kwargs["now_ms"])
                self.assertFalse({"result", "actions", "setup", "acceptance", "forbidden", "score"} & row["data"].keys())
            observed.append([g["id"] for g in goals])
            return choose_utterance(goals, rows, **kwargs)
        with patch("cabin.users.interaction.choose_utterance", audit):
            self.assertEqual(self.report(4)["task"]["status"], "passed")
        self.assertEqual(observed[0], ["zoo"])
