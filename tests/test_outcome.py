"""Tests for the outcome layer: the four verification categories for
registered models (unverified, verified_surviving, weakened, retired),
the inspection-opportunity counting rule (a run counts only when it
brought in new dots; re-reading the same data never counts), the
classification keyword groups that keep generic announcement verbs
from classifying an item on their own, and the bundled initial
ruleset state that a fresh clone reproduces the README numbers from.
"""

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from baseline_agent import model
from baseline_agent.classify import classify
from baseline_agent.run import run_pipeline

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def deadline_in(seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def _record(status="active", opportunities=0, first_seen="2026-12-06"):
    return {"model_id": "M-001", "status": status,
            "inspection_opportunities": opportunities, "first_seen": first_seen}


class VerificationStatusTest(unittest.TestCase):
    def test_unverified_until_enough_inspection(self):
        self.assertEqual(model.verification_status(_record(opportunities=0), "2026-12-06"), "unverified")
        self.assertEqual(model.verification_status(_record(opportunities=2), "2026-12-06"), "unverified")
        self.assertEqual(model.verification_status(_record(opportunities=2), "2026-12-19"), "unverified")

    def test_verified_after_three_runs_with_new_dots(self):
        self.assertEqual(model.verification_status(_record(opportunities=3), "2026-12-06"), "verified_surviving")

    def test_elapsed_time_alone_never_verifies(self):
        # Definition tightened 2026-12-06: a model registered 14 days
        # ago (or far longer) with zero inspection opportunities stays
        # unverified. Time passing without new dots gives the falsifier
        # nothing to be checked against, so it must never promote a
        # model to verified_surviving on its own.
        record = _record(opportunities=0, first_seen="2026-12-06")
        self.assertEqual(model.verification_status(record, "2026-12-20"), "unverified")
        self.assertEqual(model.verification_status(record, "2027-12-06"), "unverified")
        counts = model.verification_counts([record], "2027-12-06")
        self.assertEqual(counts["verified_surviving"], 0)
        self.assertEqual(counts["unverified"], 1)

    def test_elapsed_time_does_not_substitute_for_missing_inspection(self):
        # Even with some inspection opportunities, elapsed time cannot
        # make up the remainder: 2 opportunities stay unverified no
        # matter how much time passes.
        record = _record(opportunities=2, first_seen="2026-12-06")
        self.assertEqual(model.verification_status(record, "2027-12-06"), "unverified")

    def test_weakened_and_retired_follow_registry_status(self):
        self.assertEqual(model.verification_status(_record(status="weakened", opportunities=9), "2026-12-06"), "weakened")
        self.assertEqual(model.verification_status(_record(status="retired", opportunities=9), "2026-12-06"), "retired")

    def test_counts_always_cover_all_four_categories(self):
        registry = [_record(opportunities=3), _record(), _record(status="retired", opportunities=3)]
        counts = model.verification_counts(registry, "2026-12-06")
        self.assertEqual(counts, {"verified_surviving": 1, "unverified": 1, "weakened": 0, "retired": 1})

    def test_reread_never_counts_as_inspection(self):
        registry = [_record()]
        counted = model.note_inspection_opportunities(registry, {"M-001"}, new_dots_added=0)
        self.assertEqual(counted, 0)
        self.assertEqual(registry[0]["inspection_opportunities"], 0)
        counted = model.note_inspection_opportunities(registry, {"M-001"}, new_dots_added=5)
        self.assertEqual(counted, 1)
        self.assertEqual(registry[0]["inspection_opportunities"], 1)
        # A model registered by the current run is not in the
        # pre-existing set and gains no opportunity from its own run.
        fresh = [{"model_id": "M-002", "inspection_opportunities": 0}]
        model.note_inspection_opportunities(fresh, {"M-001"}, new_dots_added=5)
        self.assertEqual(fresh[0]["inspection_opportunities"], 0)


class PipelineVerificationTest(unittest.TestCase):
    def test_snapshot_runs_stamp_categories_and_rereads_do_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            shutil.copytree(PROJECT_ROOT / "config", project / "config")
            shutil.copytree(PROJECT_ROOT / "fixtures", project / "fixtures")
            out = Path(tmp) / "output"
            run_pipeline("snapshot", project, out, deadline=deadline_in(3600))
            state = json.loads((out / "state.json").read_text(encoding="utf-8"))
            self.assertTrue(state["models"])
            for record in state["models"]:
                self.assertEqual(record["inspection_opportunities"], 0)
                self.assertEqual(record["verification_status"], "unverified")
            self.assertEqual(state["outcome"]["counts"]["verified_surviving"], 0)
            self.assertEqual(state["outcome"]["unit"], "verified surviving model")
            # A second run over the same fixtures adds no dots, so it
            # is a re-read: opportunities stay at zero.
            run_pipeline("snapshot", project, out, deadline=deadline_in(3600))
            state = json.loads((out / "state.json").read_text(encoding="utf-8"))
            for record in state["models"]:
                self.assertEqual(record["inspection_opportunities"], 0)


class ClassificationGroupTest(unittest.TestCase):
    RULES = {"categories": [
        {"name": "Model Release", "priority": 1, "sources": [],
         "keywords": ["new model", "gpt-5", "foundation model"],
         "keyword_groups": [["introducing", "model"], ["introducing", "gpt"], ["releasing", "model"]]},
        {"name": "Product and Platform", "priority": 2, "sources": [],
         "keywords": ["api", "platform", "app"]},
    ]}

    def test_generic_verb_alone_does_not_classify(self):
        item = {"title": "Introducing our partner programme", "text": "Introducing a new programme for partners.", "source": "Blog"}
        self.assertIsNone(classify(item, self.RULES))
        item = {"title": "Releasing our annual community update", "text": "Releasing the update today.", "source": "Blog"}
        self.assertIsNone(classify(item, self.RULES))

    def test_compound_group_classifies(self):
        item = {"title": "Introducing a smaller, faster model", "text": "Today we are introducing our model.", "source": "Blog"}
        self.assertEqual(classify(item, self.RULES), "Model Release")
        item = {"title": "Introducing GPT-9", "text": "Introducing GPT-9 to the API.", "source": "Blog"}
        self.assertEqual(classify(item, self.RULES), "Model Release")

    def test_single_specific_keyword_still_classifies(self):
        item = {"title": "A new foundation model for science", "text": "Details inside.", "source": "Blog"}
        self.assertEqual(classify(item, self.RULES), "Model Release")


class InitialRulesetTest(unittest.TestCase):
    def test_committed_ruleset_is_the_initial_state(self):
        rules = json.loads((PROJECT_ROOT / "config" / "rules.json").read_text(encoding="utf-8"))
        initial = json.loads((PROJECT_ROOT / "config" / "rules.initial.json").read_text(encoding="utf-8"))
        self.assertEqual(rules, initial)
        self.assertEqual(rules["version"], 1)
        self.assertFalse(any(c.get("promoted_by") for c in rules["categories"]))
        model_release = next(c for c in rules["categories"] if c["name"] == "Model Release")
        self.assertNotIn("introducing", model_release["keywords"])
        self.assertNotIn("releasing", model_release["keywords"])
        self.assertTrue(model_release.get("keyword_groups"))


if __name__ == "__main__":
    unittest.main()
