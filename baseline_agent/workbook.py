"""State storage and workbook rendering.

output/state.json is the agent's database: every baseline entry,
open item, and change log record lives there. output/baseline.xlsx
and the CSV mirrors are rendered fresh from state on every run and
written through a temporary file, so a stopped or failed run can
never leave a half-written workbook behind.
"""

import csv
import json
import os
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

SHEET_ORDER = ["Structure Map", "Baseline", "Connections", "Model", "Evolution Log", "Classification Rules", "Open Items", "Change Log"]

BASELINE_FIELDS = ["date", "title", "source", "url", "category", "summary", "status"]
BASELINE_HEADERS = ["Date", "Title", "Source", "URL", "Category", "Summary", "Status"]
CONNECTION_FIELDS = ["connection_id", "type", "basis", "dot_a", "dot_b", "dots", "strength", "detail"]
CONNECTION_HEADERS = ["Connection ID", "Type", "Basis", "Dot A", "Dot B", "Dots", "Strength", "Detail"]
MODEL_FIELDS = ["model_id", "rule", "status", "statement", "mechanism", "supporting_dots", "categories", "quantitative_evidence", "qualitative_evidence", "counter_evidence", "falsifier", "verification_status", "inspection_opportunities"]
MODEL_HEADERS = ["Model ID", "Rule", "Status", "Model Statement", "Underlying Mechanism", "Supporting Dots", "Categories", "Quantitative Evidence", "Qualitative Evidence", "Counter-Evidence and Limits", "Falsifier", "Verification Status", "Inspection Opportunities"]
EVOLUTION_FIELDS = ["timestamp", "kind", "detail", "reason", "before", "after"]
EVOLUTION_HEADERS = ["Timestamp", "Kind", "Detail", "Reason", "Before", "After"]
OPEN_ITEM_FIELDS = ["date_raised", "item", "source", "url", "reason"]
OPEN_ITEM_HEADERS = ["Date Raised", "Item", "Source", "URL", "Reason"]
CHANGE_LOG_FIELDS = ["timestamp", "mode", "goal", "deadline", "fetched", "added", "duplicates_skipped", "open_items_raised", "failures", "steps_dropped", "plan_vs_actual", "on_time", "stop_reason", "connections", "models", "metrics_summary", "gap_unmet", "gap_detail"]
CHANGE_LOG_HEADERS = ["Timestamp", "Mode", "Goal", "Deadline", "Fetched", "Added", "Duplicates Skipped", "Open Items Raised", "Failures", "Steps Dropped", "Plan vs Actual", "On Time", "Stop Reason", "Connections", "Models", "Metrics Summary", "Gap Unmet", "Gap Detail"]
RULE_FIELDS = ["priority", "category", "definition", "keywords", "sources"]
RULE_HEADERS = ["Priority", "Category", "Definition", "Keywords", "Sources"]
STRUCTURE_FIELDS = ["section", "location", "contents", "update_cadence", "owner", "approval_boundary"]
STRUCTURE_HEADERS = ["Section", "Location", "Contents", "Update Cadence", "Owner", "Approval Boundary"]

STRUCTURE_ROWS = [
    {
        "section": "Operating model",
        "location": "Structure Map (this sheet)",
        "contents": "The agent is goal-driven, not time-triggered. There is no schedule. A run starts when a goal and an absolute deadline are given (config/goal.json, or a launch input). The agent derives a backward plan from the deadline, then runs the full pipeline against it: collect dots, classify, compute quantitative metrics, apply qualitative coding, connect the dots by looking backwards across the accumulated baseline, generate threshold-based models, and write the workbook. It re-plans on variance, and escalates infeasibility as an open item.",
        "update_cadence": "Every run, rendered from the agent configuration",
        "owner": "baseline-agent",
        "approval_boundary": "The agent may drop optional steps, in the goal's defined drop order, when the plan no longer fits. It may not move the deadline, change the goal, change the workbook structure, or add sources.",
    },
    {
        "section": "Goal and backward plan",
        "location": "config/goal.json (repository); plan versus actual recorded in Change Log",
        "contents": "The goal spec: objective, deadline, definition of done, deliverable, constraints, step estimates, and the drop order for optional steps. The backward plan (latest start and finish per step) is computed from the deadline at the start of each run.",
        "update_cadence": "Goal set by a human per run; plan derived by the agent every run",
        "owner": "Human maintainer (goal); baseline-agent (plan)",
        "approval_boundary": "The goal and deadline are human inputs. The agent derives and revises the plan, and records plan versus actual, but never edits the goal spec.",
    },
    {
        "section": "Market baseline",
        "location": "Baseline",
        "contents": "The dots: classified entries collected from the allowlisted public sources: date, title, source, URL, category, summary, status. Each dot also carries its qualitative codes (claim type, direction, entities, keywords) in state, computed under config/qualitative.json.",
        "update_cadence": "Every run",
        "owner": "baseline-agent",
        "approval_boundary": "The agent may append entries that the classification rules resolve. It may not edit or delete entries already in the baseline.",
    },
    {
        "section": "Quantitative and qualitative analysis",
        "location": "Computed in the quant and qual steps; latest metrics summarized in the Change Log",
        "contents": "Quantitative: per-category counts and shares, counts by source, publication velocity (dots per ISO week), keyword frequency, and deltas against the previous run. Qualitative: rule-based codes per dot (claim type, direction, entities, keywords) from config/qualitative.json. Dots no claim-type rule covers are coded uncoded and counted, never force-coded.",
        "update_cadence": "Every run, recomputed over the full accumulated baseline",
        "owner": "baseline-agent",
        "approval_boundary": "The agent computes and records the metrics and codes. It may not change the coding configuration; that is a human decision in config/qualitative.json.",
    },
    {
        "section": "Connections",
        "location": "Connections",
        "contents": "Connections between dots, computed by looking backwards across the accumulated baseline: shared configured entities, shared keywords across different categories, and entity threads over time. Each connection records its basis, the dots involved, and a strength (count of shared signals).",
        "update_cadence": "Every run, recomputed over the full accumulated baseline",
        "owner": "baseline-agent",
        "approval_boundary": "Connections are computed by fixed rules from the codes on the dots. The agent may not add a connection the rules did not produce.",
    },
    {
        "section": "Models",
        "location": "Model",
        "contents": "Structured hypotheses generated from the metrics and connections by explicit threshold rules (entity convergence, category share rise, long thread). Each model states its underlying mechanism, quantitative and qualitative evidence, counter-evidence and limits, and a falsifier. Models persist across runs in a registry with a status (active, weakened, retired): on every run each model is re-checked against all current dots, and a model whose falsifier condition is met is weakened, then retired if the condition is met again. Each model also carries a verification category, the project's unit of outcome: unverified, verified_surviving (at least 3 later runs that brought in new dots since registration, with the falsifier never met; re-reading the same data does not count, and elapsed time alone never verifies), weakened, or retired. Models are hypotheses, not conclusions. If no pattern meets a threshold, no model is produced and that fact is logged in the Change Log.",
        "update_cadence": "Every run, regenerated and reconciled over the full accumulated baseline",
        "owner": "baseline-agent",
        "approval_boundary": "The agent may only produce models its generation rules trigger. It may not invent a model, soften a falsifier, or present a model as a conclusion.",
    },
    {
        "section": "Evolution log",
        "location": "Evolution Log",
        "contents": "Every self-change the agent makes, with the gap or metric that triggered it and before and after values where applicable: sources activated from the reserve pool, sources retired, classification rules promoted, model generation thresholds adjusted, model status changes, and form changes (the next run's collection form, also written to output/gap-report.md). Nothing changes silently.",
        "update_cadence": "Every run, append only",
        "owner": "baseline-agent",
        "approval_boundary": "Self-changes are bounded by config/evolution.json (floors, ceilings, one step per run). The agent may not change its own code, move a deadline, or edit the goal. The single configuration write allowed at run time is a promoted rule in config/rules.json through the promotion path.",
    },
    {
        "section": "Classification rules",
        "location": "Classification Rules",
        "contents": "The rules from config/rules.json, rendered as a table: priority, category, definition, keywords, sources. Agent-promoted rules are marked in their definition text with the promotion date.",
        "update_cadence": "Every run, rendered from config/rules.json",
        "owner": "baseline-agent",
        "approval_boundary": "The agent renders the rules. It may change them only through the bounded promotion path (a new lowest-priority rule mined from unclassified items, versioned and logged in the Evolution Log). All other rule changes are human decisions in config/rules.json.",
    },
    {
        "section": "Unresolved items",
        "location": "Open Items",
        "contents": "Items the agent could not classify, sources it could not fetch, and goals it could not meet by their deadline, each with the reason (including needed versus available seconds for infeasible goals) and the date raised.",
        "update_cadence": "Every run",
        "owner": "baseline-agent",
        "approval_boundary": "The agent must record anything it cannot resolve here. It may not guess a category, invent a summary, deliver late silently, or drop an item to clear this sheet.",
    },
    {
        "section": "Run history",
        "location": "Change Log",
        "contents": "One row per run: timestamp, mode, goal, deadline, items fetched, added, duplicates skipped, open items raised, failures, optional steps dropped, the plan versus actual record per step, whether the run finished on time, the stop reason when a run stopped early, the connection and model counts, a summary of the latest quantitative metrics, and the gap: how many target-state conditions were unmet at the end of the run, and which.",
        "update_cadence": "Every run, append only",
        "owner": "baseline-agent",
        "approval_boundary": "Append only. Past rows are never rewritten.",
    },
    {
        "section": "Source allowlist and reserve pool",
        "location": "config/sources.json and config/source_candidates.json (repository); source states in output/state.json",
        "contents": "The public feeds and API the agent is allowed to fetch, plus per-source and fetch limits, and the reserve pool the agent may activate from when the gap is large. Each source has a state (active, reserve, retired) with failure and zero-yield streaks.",
        "update_cadence": "Allowlist and pool changed only by a human commit; states updated by the agent every run",
        "owner": "Human maintainer (lists); baseline-agent (states)",
        "approval_boundary": "The agent never adds, removes, or replaces a source definition, and never fetches a domain outside the allowlist and the pool. It may only move a pool source to active under the gap rule, and retire an active source under the failure or zero-yield rules, each logged in the Evolution Log.",
    },
]


def empty_state():
    return {
        "baseline": [],
        "open_items": [],
        "change_log": [],
        "seen_urls": {},
        "seen_titles": {},
        "connections": [],
        "models": [],
        "metrics": {},
        "metrics_history": [],
        "model_note": "",
        "sources": {},
        "evolution_log": [],
        "gap": {},
        "model_params": {},
        "rule_stats": {},
        "unclassified": [],
        "outcome": {},
    }


def load_state(output_dir):
    path = Path(output_dir) / "state.json"
    if not path.exists():
        return empty_state()
    with open(path, encoding="utf-8") as fh:
        state = json.load(fh)
    for key, default in empty_state().items():
        state.setdefault(key, default)
    return state


def save_state(output_dir, state):
    path = Path(output_dir) / "state.json"
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def rules_rows(rules):
    rows = []
    for rule in sorted(rules["categories"], key=lambda c: c["priority"]):
        keywords = list(rule["keywords"])
        keywords += [" + ".join(group) + " (all required)" for group in rule.get("keyword_groups", [])]
        rows.append(
            {
                "priority": rule["priority"],
                "category": rule["name"],
                "definition": rule["definition"],
                "keywords": ", ".join(keywords),
                "sources": ", ".join(rule.get("sources", [])),
            }
        )
    return rows


def _write_sheet(ws, headers, rows, fields, widths):
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append([row.get(f, "") for f in fields])
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"


def render_workbook(output_dir, state, rules):
    wb = Workbook()

    ws = wb.active
    ws.title = "Structure Map"
    _write_sheet(ws, STRUCTURE_HEADERS, STRUCTURE_ROWS, STRUCTURE_FIELDS, [22, 30, 60, 26, 16, 70])

    ws = wb.create_sheet("Baseline")
    baseline = sorted(state["baseline"], key=lambda r: (r["date"], r["title"]), reverse=True)
    _write_sheet(ws, BASELINE_HEADERS, baseline, BASELINE_FIELDS, [12, 70, 18, 55, 20, 80, 12])

    ws = wb.create_sheet("Connections")
    _write_sheet(ws, CONNECTION_HEADERS, state.get("connections", []), CONNECTION_FIELDS, [13, 30, 55, 45, 45, 80, 10, 80])

    ws = wb.create_sheet("Model")
    _write_sheet(ws, MODEL_HEADERS, state.get("models", []), MODEL_FIELDS, [10, 24, 10, 70, 80, 13, 30, 60, 50, 70, 60, 18, 13])

    ws = wb.create_sheet("Evolution Log")
    _write_sheet(ws, EVOLUTION_HEADERS, state.get("evolution_log", []), EVOLUTION_FIELDS, [22, 20, 70, 80, 30, 30])

    ws = wb.create_sheet("Classification Rules")
    _write_sheet(ws, RULE_HEADERS, rules_rows(rules), RULE_FIELDS, [10, 22, 60, 90, 16])

    ws = wb.create_sheet("Open Items")
    open_items = sorted(state["open_items"], key=lambda r: r["date_raised"], reverse=True)
    _write_sheet(ws, OPEN_ITEM_HEADERS, open_items, OPEN_ITEM_FIELDS, [12, 70, 18, 55, 45])

    ws = wb.create_sheet("Change Log")
    _write_sheet(ws, CHANGE_LOG_HEADERS, state["change_log"], CHANGE_LOG_FIELDS, [22, 10, 45, 22, 10, 10, 16, 15, 10, 18, 95, 9, 55, 12, 8, 70, 10, 60])

    out = Path(output_dir) / "baseline.xlsx"
    tmp = out.with_suffix(".xlsx.tmp")
    wb.save(tmp)
    os.replace(tmp, out)


def _write_csv(path, headers, rows, fields):
    tmp = path.with_suffix(".csv.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([row.get(f, "") for f in fields])
    os.replace(tmp, path)


def render_gap_report(output_dir, state, goal, run_entries, next_plan_text, run_summary):
    """Write output/gap-report.md: the run's form-changing record. The
    goal, the measured state, the gap per condition, what the agent
    changed about itself this run, and what it plans to do next run
    and why (derived from the gap, not from a clock)."""
    metrics = state.get("metrics", {})
    gap = state.get("gap", {})
    lines = [
        "# Gap report",
        "",
        f"Generated by baseline-agent on {run_summary['timestamp']} (mode: {run_summary['mode']}, on time: {run_summary['on_time']}).",
        "",
        "## Goal",
        "",
        f"- Objective: {goal['objective']}",
        f"- Deliverable: {goal['deliverable']}",
        f"- Deadline for this run: {run_summary['deadline']}",
        "",
        "## Current state",
        "",
        f"- Dots in the baseline: {metrics.get('total_dots', 0)} (window {metrics.get('date_from', '')} to {metrics.get('date_to', '')})",
        f"- Connections: {len(state.get('connections', []))}",
        f"- Active models: {sum(1 for m in state.get('models', []) if m.get('status') == 'active')} of {len(state.get('models', []))} in the registry",
        f"- Outcome (verified surviving models): {state.get('outcome', {}).get('counts', {}).get('verified_surviving', 0)}"
        + (f"; verification categories: " + ", ".join(
            f"{name} {count}" for name, count in state.get("outcome", {}).get("counts", {}).items())
           if state.get("outcome", {}).get("counts") else ""),
        f"- Uncoded share: {metrics.get('uncoded_share', 0.0)}% ({metrics.get('uncoded_count', 0)} dots)",
        f"- Distinct sources with dots: {len(metrics.get('source_counts', {}))}",
        f"- Active sources: {', '.join(sorted(sid for sid, s in state.get('sources', {}).items() if s['status'] == 'active')) or 'none'}",
        "",
        "## Gap to the target state",
        "",
    ]
    conditions = gap.get("conditions", {})
    if conditions:
        lines.append("| Condition | Target | Current | Status |")
        lines.append("| --- | --- | --- | --- |")
        for name, cond in conditions.items():
            lines.append(f"| {name} | {cond['target']} | {cond['current']} | {'met' if cond['met'] else 'UNMET'} |")
        lines.append("")
        lines.append(f"Unmet conditions: {gap.get('unmet_count', 0)}")
    else:
        lines.append("No gap has been measured yet.")
    lines += ["", "## What the agent changed about itself this run", ""]
    if run_entries:
        for entry in run_entries:
            before_after = f" ({entry['before']} -> {entry['after']})" if entry.get("before") or entry.get("after") else ""
            lines.append(f"- {entry['kind']}: {entry['detail']}{before_after}. Reason: {entry['reason']}")
    else:
        lines.append("- Nothing. No self-change rule fired this run.")
    lines += ["", "## Plan for the next run", "", next_plan_text, ""]
    path = Path(output_dir) / "gap-report.md"
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp, path)


def render_csvs(output_dir, state, rules):
    csv_dir = Path(output_dir) / "csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    baseline = sorted(state["baseline"], key=lambda r: (r["date"], r["title"]), reverse=True)
    _write_csv(csv_dir / "baseline.csv", BASELINE_HEADERS, baseline, BASELINE_FIELDS)
    _write_csv(csv_dir / "connections.csv", CONNECTION_HEADERS, state.get("connections", []), CONNECTION_FIELDS)
    _write_csv(csv_dir / "model.csv", MODEL_HEADERS, state.get("models", []), MODEL_FIELDS)
    _write_csv(csv_dir / "evolution_log.csv", EVOLUTION_HEADERS, state.get("evolution_log", []), EVOLUTION_FIELDS)
    _write_csv(csv_dir / "structure_map.csv", STRUCTURE_HEADERS, STRUCTURE_ROWS, STRUCTURE_FIELDS)
    _write_csv(csv_dir / "classification_rules.csv", RULE_HEADERS, rules_rows(rules), RULE_FIELDS)
    open_items = sorted(state["open_items"], key=lambda r: r["date_raised"], reverse=True)
    _write_csv(csv_dir / "open_items.csv", OPEN_ITEM_HEADERS, open_items, OPEN_ITEM_FIELDS)
    _write_csv(csv_dir / "change_log.csv", CHANGE_LOG_HEADERS, state["change_log"], CHANGE_LOG_FIELDS)
