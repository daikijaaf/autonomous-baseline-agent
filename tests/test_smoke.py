"""Smoke tests: a snapshot-mode goal run on the bundled fixtures into
a temp directory must produce a workbook with the seven sheets in
order, real baseline rows, connections and models computed from the
dots, a plan versus actual record, and a second identical run must
add nothing. A goal whose deadline cannot fit the required steps must
stop with an infeasibility open item. Separate unit tests cover the
connection and model generation rules on synthetic dots."""

import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook

from baseline_agent import analyze, connect, evolution, model
from baseline_agent.run import run_pipeline
from baseline_agent.workbook import SHEET_ORDER

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def make_project_copy(tmp):
    """Copy config and fixtures into a temp project root so a test run
    can never mutate the real config (rule promotion writes rules.json
    under the project root by design)."""
    root = Path(tmp) / "project"
    shutil.copytree(PROJECT_ROOT / "config", root / "config")
    shutil.copytree(PROJECT_ROOT / "fixtures", root / "fixtures")
    return root


def deadline_in(seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


class SnapshotRunTest(unittest.TestCase):
    def test_snapshot_run_and_idempotency(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project_copy(tmp)
            out = Path(tmp) / "output"
            first = run_pipeline("snapshot", project, out, deadline=deadline_in(3600))
            self.assertGreater(first["fetched"], 0)
            self.assertGreater(first["added"], 0)
            self.assertTrue(first["on_time"])

            wb = load_workbook(out / "baseline.xlsx")
            self.assertEqual(wb.sheetnames, SHEET_ORDER)
            baseline = wb["Baseline"]
            self.assertEqual(baseline.max_row - 1, first["added"])
            headers = [c.value for c in baseline[1]]
            self.assertEqual(headers, ["Date", "Title", "Source", "URL", "Category", "Summary", "Status"])

            # Connection and modeling layers ran on the collected dots.
            self.assertGreater(first["connections"], 0)
            connections = wb["Connections"]
            self.assertEqual(connections.max_row - 1, first["connections"])
            conn_headers = [c.value for c in connections[1]]
            self.assertEqual(conn_headers[1], "Type")
            models_sheet = wb["Model"]
            self.assertEqual(models_sheet.max_row - 1, first["models"])
            model_headers = [c.value for c in models_sheet[1]]
            self.assertEqual(model_headers[2], "Status")
            self.assertEqual(model_headers[3], "Model Statement")
            self.assertEqual(model_headers[10], "Falsifier")
            self.assertIn("Evolution Log", wb.sheetnames)
            self.assertTrue((out / "gap-report.md").exists())
            change_log = wb["Change Log"]
            self.assertEqual(change_log.max_row - 1, 1)
            plan_cell = change_log.cell(row=2, column=11).value  # Plan vs Actual
            self.assertIn("collect", plan_cell)
            self.assertIn("actual", plan_cell)

            second = run_pipeline("snapshot", project, out, deadline=deadline_in(3600))
            self.assertEqual(second["added"], 0)
            self.assertGreater(second["duplicates_skipped"], 0)
            wb2 = load_workbook(out / "baseline.xlsx")
            self.assertEqual(wb2["Baseline"].max_row, baseline.max_row)
            self.assertEqual(wb2["Change Log"].max_row - 1, 2)

    def test_infeasible_goal_stops_with_open_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project_copy(tmp)
            out = Path(tmp) / "output"
            # Required steps plus buffer need 310s; 60s cannot fit.
            stats = run_pipeline("snapshot", project, out, deadline=deadline_in(60))
            self.assertTrue(stats["infeasible"])
            self.assertEqual(stats["added"], 0)
            wb = load_workbook(out / "baseline.xlsx")
            reasons = [wb["Open Items"].cell(row=r, column=5).value for r in range(2, wb["Open Items"].max_row + 1)]
            self.assertTrue(any("infeasible" in (r or "") for r in reasons))


def _dot(title, url, category, date_str, entities, keywords, claim_type="announcement"):
    return {
        "date": date_str,
        "title": title,
        "source": "Test Source",
        "url": url,
        "category": category,
        "summary": title,
        "status": "Classified",
        "claim_type": claim_type,
        "direction": "uncoded",
        "entities": entities,
        "keywords": keywords,
    }


class ConnectionAndModelTest(unittest.TestCase):
    def setUp(self):
        self.dots = [
            _dot("OpenAI launches a model", "https://example.com/1", "Model Release", "2026-01-01", ["OpenAI"], ["model", "api", "training"]),
            _dot("OpenAI safety policy", "https://example.com/2", "Policy and Safety", "2026-02-15", ["OpenAI"], ["safety", "policy"]),
            _dot("OpenAI research paper", "https://example.com/3", "Research Paper", "2026-03-20", ["OpenAI"], ["model", "benchmark", "training"]),
            _dot("Unrelated funding note", "https://example.com/4", "Business and Funding", "2026-03-21", [], ["funding"]),
        ]

    def test_connections_cover_all_three_kinds(self):
        connections = connect.compute_connections(self.dots)
        types = {c["type"] for c in connections}
        self.assertIn("shared_entity", types)
        self.assertIn("thread", types)
        self.assertIn("shared_keywords_cross_category", types)
        entity_conn = next(c for c in connections if c["type"] == "shared_entity")
        self.assertEqual(entity_conn["strength"], 3)
        thread = next(c for c in connections if c["type"] == "thread")
        self.assertIn("78 days", thread["detail"])

    def test_models_from_threshold_rules(self):
        qual_cfg = {"entities": ["OpenAI"], "keywords": ["model"], "claim_types": [], "directions": []}
        metrics = analyze.compute_metrics(self.dots, qual_cfg)
        connections = connect.compute_connections(self.dots)
        models = model.generate_models(self.dots, metrics, connections)
        rules = {m["rule"] for m in models}
        self.assertIn("R1 entity_convergence", rules)
        self.assertIn("R3 long_thread", rules)
        for m in models:
            self.assertTrue(m["mechanism"])
            self.assertTrue(m["falsifier"])
            self.assertGreaterEqual(m["supporting_dots"], 2)

    def test_no_model_below_threshold(self):
        dots = [_dot("Single dot", "https://example.com/9", "Model Release", "2026-01-01", ["OpenAI"], ["model"])]
        qual_cfg = {"entities": ["OpenAI"], "keywords": ["model"], "claim_types": [], "directions": []}
        metrics = analyze.compute_metrics(dots, qual_cfg)
        models = model.generate_models(dots, metrics, connect.compute_connections(dots))
        self.assertEqual(models, [])


class EvolutionTest(unittest.TestCase):
    EVO = {
        "activation": {"gap_unmet_threshold": 3, "max_active_sources": 8},
        "retirement": {"consecutive_fetch_failures": 2, "consecutive_zero_new_runs": 3},
        "promotion": {"unclassified_share_threshold_percent": 20.0, "min_keyword_frequency": 3,
                      "min_unclassified_coded": 3, "stopwords": ["about"]},
        "gap": {"expanded_max_items": 120, "max_items_ceiling": 120},
        "approach_adaptation": {"zero_model_runs_before_adjustment": 2, "single_source_share_threshold": 0.5},
        "model_params": {},
    }

    def test_gap_computation(self):
        state = {
            "metrics": {"total_dots": 50, "uncoded_share": 10.0, "category_counts": {"A": 30, "B": 20},
                        "source_counts": {"S1": 30, "S2": 20}},
            "connections": [{}] * 12,
            "models": [{"status": "active"}, {"status": "weakened"}],
        }
        target = {"min_dots": 40, "min_dots_per_category": 25, "max_uncoded_share_percent": 20.0,
                  "min_connections": 10, "min_models": 2, "min_distinct_sources": 3}
        gap = evolution.compute_gap(state, target)
        self.assertEqual(gap["conditions"]["min_dots"]["current"], 50)
        self.assertTrue(gap["conditions"]["min_dots"]["met"])
        self.assertFalse(gap["conditions"]["min_dots_per_category"]["met"])  # min category is 20
        self.assertFalse(gap["conditions"]["min_models"]["met"])  # only active models count
        self.assertFalse(gap["conditions"]["min_distinct_sources"]["met"])
        self.assertEqual(gap["unmet_count"], 3)

    def test_activation_only_when_gap_large_and_bounded(self):
        candidates = {"sources": [{"id": "r1"}, {"id": "r2"}, {"id": "r3"}]}
        state = {"sources": {"a": {"status": "active"}, "r1": {"status": "reserve"},
                             "r2": {"status": "reserve"}, "r3": {"status": "retired"}}}
        small_gap = {"unmet_count": 1, "unmet": [], "conditions": {}}
        self.assertEqual(evolution.decide_activation(state, small_gap, candidates, self.EVO), [])
        large_gap = {"unmet_count": 4, "unmet": ["min_dots"], "conditions": {}}
        self.assertEqual(evolution.decide_activation(state, large_gap, candidates, self.EVO), ["r1", "r2"])
        uncoded_gap = {"unmet_count": 1, "unmet": ["max_uncoded_share_percent"],
                       "conditions": {"max_uncoded_share_percent": {"met": False}}}
        self.assertEqual(evolution.decide_activation(state, uncoded_gap, candidates, self.EVO), ["r1", "r2"])

    def test_retirement_rules(self):
        state = {"sources": {
            "failer": {"status": "active", "consecutive_failures": 1, "consecutive_zero_new": 0, "total_new": 5, "runs_collected": 3},
            "dry": {"status": "active", "consecutive_failures": 0, "consecutive_zero_new": 2, "total_new": 5, "runs_collected": 3},
            "fresh": {"status": "active", "consecutive_failures": 0, "consecutive_zero_new": 2, "total_new": 5, "runs_collected": 3},
        }}
        run_stats = {
            "failer": {"attempted": True, "failed": True, "new_dots": 0},
            "dry": {"attempted": True, "failed": False, "new_dots": 0},
            "fresh": {"attempted": True, "failed": False, "new_dots": 2},
        }
        entries = evolution.update_source_states(state, run_stats, self.EVO, "2026-12-06T00:00:00+00:00")
        self.assertEqual(state["sources"]["failer"]["status"], "retired")
        self.assertEqual(state["sources"]["dry"]["status"], "retired")
        self.assertEqual(state["sources"]["fresh"]["status"], "active")
        self.assertEqual(state["sources"]["fresh"]["consecutive_zero_new"], 0)
        self.assertEqual(len(entries), 2)

    def test_promotion_bounds(self):
        rules = {"version": 1, "categories": [
            {"name": "Research Paper", "priority": 1, "keywords": ["paper", "benchmark"], "sources": []},
        ]}
        cfg = {"promotion": self.EVO["promotion"]}
        unclassified = [
            {"title": "Quantum widget study 0", "summary": "A quantum widget for grids"},
            {"title": "Quantum device study 1", "summary": "Quantum device results"},
            {"title": "Quantum sensor study 2", "summary": "Quantum sensor notes"},
            {"title": "Quantum widget study 3", "summary": "Quantum widget update"},
        ] + [{"title": "Benchmark results daily", "summary": "All about the benchmark"}]
        rule, info = evolution.mine_promotion(unclassified, rules, cfg, "2026-12-06")
        self.assertIsNotNone(rule)
        self.assertEqual(rule["keywords"], ["quantum"])
        self.assertEqual(rule["promoted_by"], "agent")
        self.assertGreater(rule["priority"], 1)
        # Collision: 'benchmark' is an existing category keyword, so a
        # corpus whose only frequent token is 'benchmark' promotes nothing.
        colliding = [{"title": "Benchmark benchmark benchmark", "summary": "benchmark"} for _ in range(4)]
        rule2, _ = evolution.mine_promotion(colliding, rules, cfg, "2026-12-06")
        self.assertIsNone(rule2)
        # Too few: a keyword in only 2 items promotes nothing.
        sparse = [{"title": "Zephyr one", "summary": ""}, {"title": "Zephyr two", "summary": ""}]
        rule3, _ = evolution.mine_promotion(sparse, rules, cfg, "2026-12-06")
        self.assertIsNone(rule3)

    def test_model_status_transitions(self):
        dots = [
            _dot("OpenAI a", "https://example.com/1", "Model Release", "2026-01-01", ["OpenAI"], ["model"]),
            _dot("OpenAI b", "https://example.com/2", "Policy and Safety", "2026-01-05", ["OpenAI"], ["safety"]),
            _dot("OpenAI c", "https://example.com/3", "Research Paper", "2026-01-09", ["OpenAI"], ["model"]),
        ]
        qual_cfg = {"entities": ["OpenAI"], "keywords": ["model"], "claim_types": [], "directions": []}
        metrics = analyze.compute_metrics(dots, qual_cfg)
        candidates = model.generate_models(dots, metrics, connect.compute_connections(dots))
        registry, log, produced = model.reconcile_models([], candidates, dots, metrics, "2026-01-10")
        self.assertEqual(len(registry), 1)
        self.assertEqual(registry[0]["status"], "active")
        # Two runs with no new dots: the R1 falsifier (no new dots in
        # two runs) weakens the model; a third run retires it.
        registry, _, _ = model.reconcile_models(registry, candidates, dots, metrics, "2026-01-11")
        self.assertEqual(registry[0]["status"], "active")
        registry, log, _ = model.reconcile_models(registry, candidates, dots, metrics, "2026-01-12")
        self.assertEqual(registry[0]["status"], "weakened")
        self.assertTrue(any(kind == "model weakened" for kind, *_ in log))
        registry, log, _ = model.reconcile_models(registry, candidates, dots, metrics, "2026-01-13")
        self.assertEqual(registry[0]["status"], "retired")


if __name__ == "__main__":
    unittest.main()
