"""The run pipeline: plan backward from the deadline, then collect,
classify, structure, log.

The agent is goal-driven, not time-triggered. Each run:

1. Loads the goal spec and an absolute deadline, and derives a
   backward plan (latest start and finish per step) with the planner.
2. Executes the steps in order: collect, extra_sources (optional),
   classify, enrich (optional), quant, qual, connect, model, write.
   The quant, qual, connect, and model steps look backwards across the
   full accumulated baseline: quantitative metrics and rule-based
   qualitative codes per dot, connections between dots, and
   threshold-based models with falsifiers.
3. Re-plans on variance: before every step the remaining plan is
   recomputed from now; optional steps are dropped in the goal's drop
   order until the plan fits. If the required steps no longer fit,
   the run stops and the infeasibility is recorded as an open item
   with the needed and available seconds. The write step always runs:
   it is the escalation path that persists the record.

Guardrails carried over from the collection design:
- Fetch failures are isolated per source, with a failure budget.
- Deduplication is by normalized URL and title hash, across all runs,
  so re-running with the same inputs adds nothing.
- Items that match no classification rule become open items. They are
  never force-classified and never dropped silently.
- The agent writes only inside the output directory, sends nothing,
  and publishes nothing.
"""

import hashlib
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import analyze, connect, evolution, feeds, model, planner, workbook
from .classify import classify, summarize

NO_RULE_REASON = "No classification rule matched"


def normalize_url(url):
    return url.strip().rstrip("/")


def title_hash(title):
    normalized = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _utcnow():
    return datetime.now(timezone.utc)


def run_pipeline(mode, project_root, output_dir, goal_path=None, deadline=None):
    project_root = Path(project_root)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    fixtures_dir = project_root / "fixtures"

    sources_cfg = json.loads((project_root / "config" / "sources.json").read_text(encoding="utf-8"))
    rules = json.loads((project_root / "config" / "rules.json").read_text(encoding="utf-8"))
    qual_cfg = json.loads((project_root / "config" / "qualitative.json").read_text(encoding="utf-8"))
    candidates_cfg = json.loads((project_root / "config" / "source_candidates.json").read_text(encoding="utf-8"))
    evo_cfg = json.loads((project_root / "config" / "evolution.json").read_text(encoding="utf-8"))
    goal = planner.load_goal(goal_path or (project_root / "config" / "goal.json"))
    if deadline is None:
        if not goal.get("deadline"):
            raise ValueError("No deadline: set deadline in the goal spec or pass --deadline.")
        deadline = planner.parse_deadline(goal["deadline"])
    elif isinstance(deadline, str):
        deadline = planner.parse_deadline(deadline)

    limits = sources_cfg["limits"]
    constraints = goal.get("constraints", {})
    max_failures = constraints.get("max_fetch_failures", limits["max_fetch_failures"])
    max_items = constraints.get("max_items_per_run", limits["max_items_per_run"])
    per_source_cap = limits["per_source_item_cap"]
    drop_order = goal.get("drop_order", [])
    sources_by_id = {s["id"]: s for s in sources_cfg["sources"]}
    for sid in goal["required_sources"] + goal.get("optional_sources", []):
        if sid not in sources_by_id:
            raise ValueError(f"Goal references source {sid!r} which is not in the allowlist.")

    plan = planner.make_plan(goal, deadline)
    state = workbook.load_state(output_dir)
    seen_urls = state["seen_urls"]
    seen_titles = state["seen_titles"]
    open_keys = {e["url"] or (e["item"] + "|" + e["reason"]) for e in state["open_items"]}

    # Evolution setup: source states and model parameters live in
    # state and are initialized from config on first use.
    evolution.init_source_states(state, goal, sources_cfg, candidates_cfg)
    if not state.get("model_params"):
        state["model_params"] = {
            rule: {param: spec["value"] for param, spec in params.items()}
            for rule, params in evo_cfg["model_params"].items()
        }
    run_entries = []

    def record_evolution(kind, detail, reason, before="", after=""):
        entry = evolution.log_entry(_utcnow().isoformat(timespec="seconds"), kind, detail, reason, before, after)
        state["evolution_log"].append(entry)
        run_entries.append(entry)
        return entry

    # Gap-driven form for this run, derived from the gap stored by the
    # previous run: a large gap expands collection (reserve sources
    # activated in pool order, max_items toward the ceiling); a closed
    # gap contracts it (goal-required sources only). This is the
    # backward plan's second input, alongside the deadline.
    previous_gap = state.get("gap") or {}
    all_sources = {s["id"]: s for s in sources_cfg["sources"]}
    for s in candidates_cfg["sources"]:
        all_sources[s["id"]] = s
    activated = evolution.decide_activation(state, previous_gap, candidates_cfg, evo_cfg)
    for sid in activated:
        record = state["sources"][sid]
        record["status"] = "active"
        record["activated_date"] = _utcnow().date().isoformat()
        record_evolution(
            "source activated", f"Reserve source {sid} activated",
            f"Stored gap is large: {previous_gap.get('unmet_count', 0)} target conditions unmet "
            f"(threshold {evo_cfg['activation']['gap_unmet_threshold']}); unmet: {', '.join(previous_gap.get('unmet', []))}",
            "reserve", "active")
    gap_large = evolution.gap_is_large(previous_gap, evo_cfg)
    gap_closed = bool(previous_gap) and previous_gap.get("unmet_count", 1) == 0
    if gap_large:
        max_items = min(evo_cfg["gap"]["max_items_ceiling"], evo_cfg["gap"]["expanded_max_items"])
        record_evolution("form changed", f"Collection expanded for this run: max_items {max_items}, {len(activated)} reserve source(s) activated",
                         "Stored gap is large", f"max_items {constraints.get('max_items_per_run', max_items)}", f"max_items {max_items}")
    elif gap_closed:
        record_evolution("form changed", "Collection contracted for this run: goal-required sources only, standard max_items",
                         "Stored gap is closed (0 unmet conditions)", "standard form", "contracted form")

    def active_goal_sources(ids):
        return [sid for sid in ids if state["sources"].get(sid, {}).get("status") == "active"]

    collect_ids = active_goal_sources(goal["required_sources"]) + [sid for sid in activated if sid not in goal["required_sources"]]
    optional_ids = [] if gap_closed else active_goal_sources(goal.get("optional_sources", []))
    source_run_stats = {}
    name_to_id = {s["name"]: s["id"] for s in all_sources.values()}

    run_date = _utcnow().date().isoformat()
    stats = {
        "fetched": 0,
        "added": 0,
        "duplicates_skipped": 0,
        "open_items_raised": 0,
        "failures": 0,
        "stop_reason": "",
        "on_time": False,
        "infeasible": False,
        "connections": 0,
        "models": 0,
        "uncoded": 0,
        "gap_unmet": 0,
    }
    collected = []  # list of (source_id, item)
    new_entries = []
    classify_stats = {"processed": 0, "unclassified": 0}
    unclassified_urls = {u["url"] for u in state.get("unclassified", [])}

    def raise_open_item(item_title, source_name, url, reason):
        key = url or (item_title + "|" + reason)
        if key in open_keys:
            return
        open_keys.add(key)
        state["open_items"].append(
            {"date_raised": run_date, "item": item_title, "source": source_name, "url": url, "reason": reason}
        )
        stats["open_items_raised"] += 1

    def record_infeasible():
        now = _utcnow()
        needed = planner.required_seconds(plan)
        available = max(0.0, (deadline - now).total_seconds())
        reason = (
            f"Goal infeasible: required steps need {needed:.0f}s including buffer, "
            f"but only {available:.0f}s remain before the deadline."
        )
        stats["infeasible"] = True
        stats["stop_reason"] = reason
        raise_open_item("Goal infeasible for this run", "baseline-agent", "", reason)

    def collect_from(source_ids):
        for sid in source_ids:
            source = all_sources[sid]
            source_run_stats[sid] = {"attempted": True, "failed": False, "new_dots": 0}
            try:
                items, extra_failures = feeds.fetch_source(source, mode, fixtures_dir, limits, sources_cfg["hn_keywords"])
            except feeds.SourceError as exc:
                stats["failures"] += 1
                source_run_stats[sid]["failed"] = True
                raise_open_item(f"Source unavailable: {source['name']}", source["name"], "", f"Fetch failed: {exc}")
                continue
            stats["failures"] += extra_failures
            stats["fetched"] += len(items)
            for item in items:
                collected.append((sid, item))

    def step_collect():
        collect_from(collect_ids)

    def step_extra_sources():
        collect_from(optional_ids)

    def step_classify():
        processed = 0
        per_source_count = {}
        for sid, item in collected:
            if processed >= max_items:
                stats["stop_reason"] = stats["stop_reason"] or f"Run item budget reached ({max_items} items)."
                break
            if per_source_count.get(sid, 0) >= per_source_cap:
                continue
            per_source_count[sid] = per_source_count.get(sid, 0) + 1
            processed += 1
            classify_stats["processed"] = processed
            url = normalize_url(item["url"])
            thash = title_hash(item["title"])
            if url in seen_urls or thash in seen_titles:
                stats["duplicates_skipped"] += 1
                continue
            seen_urls[url] = thash
            seen_titles[thash] = url
            category = classify(item, rules)
            if category is None:
                classify_stats["unclassified"] += 1
                if url not in unclassified_urls:
                    unclassified_urls.add(url)
                    state["unclassified"].append(
                        {"date": item["date"] or run_date, "title": item["title"], "source": item["source"],
                         "url": url, "summary": summarize(item)}
                    )
                raise_open_item(item["title"], item["source"], url, NO_RULE_REASON)
                continue
            codes = analyze.code_entry(
                {"title": item["title"], "summary": summarize(item)}, qual_cfg, extra_text=item.get("text", "")
            )
            entry = {
                "date": item["date"] or run_date,
                "title": item["title"],
                "source": item["source"],
                "url": url,
                "category": category,
                "summary": summarize(item),
                "status": "Classified",
                "claim_type": codes["claim_type"],
                "direction": codes["direction"],
                "entities": codes["entities"],
                "keywords": codes["keywords"],
            }
            state["baseline"].append(entry)
            new_entries.append((entry, item))
            stats["added"] += 1
            if sid in source_run_stats:
                source_run_stats[sid]["new_dots"] += 1

    def step_enrich():
        """For new entries whose summary fell back to the title (the feed
        carried no text), fetch the item page and extract a description.
        Live mode only; in snapshot mode there is no network, so the step
        runs and enriches nothing."""
        if mode != "live":
            return
        attempted = 0
        for entry, item in new_entries:
            if attempted >= 10:
                break
            if entry["summary"] != entry["title"]:
                continue
            attempted += 1
            try:
                req = urllib.request.Request(entry["url"], headers={"User-Agent": feeds.USER_AGENT})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    if "html" not in resp.headers.get_content_type():
                        continue
                    page = resp.read(200_000).decode("utf-8", errors="ignore")
            except Exception:
                continue
            match = re.search(r'<meta[^>]+name="description"[^>]+content="([^"]+)"', page, re.I)
            if not match:
                match = re.search(r"<p[^>]*>([^<]{60,})</p>", page, re.I)
            if match:
                text = feeds.strip_html(match.group(1))
                if text:
                    entry["summary"] = summarize({"title": entry["title"], "text": text})

    def step_quant():
        """Quantitative layer: metrics over the full accumulated
        baseline, with deltas against the previous run's metrics."""
        analyze.ensure_codes(state["baseline"], qual_cfg)
        previous = state.get("metrics") or None
        metrics = analyze.compute_metrics(state["baseline"], qual_cfg, previous=previous)
        state["metrics"] = metrics
        state["metrics_history"].append(
            {"timestamp": _utcnow().isoformat(timespec="seconds"), "metrics": metrics}
        )
        stats["uncoded"] = metrics["uncoded_count"]

    def step_qual():
        """Qualitative layer: make sure every dot carries its codes,
        including dots collected by earlier versions of the agent."""
        analyze.ensure_codes(state["baseline"], qual_cfg)

    def step_connect():
        """Connection layer: looking backwards across all dots."""
        analyze.ensure_codes(state["baseline"], qual_cfg)
        state["connections"] = connect.compute_connections(state["baseline"])
        stats["connections"] = len(state["connections"])

    def step_model():
        """Modeling layer: threshold-based models from the metrics and
        connections, reconciled with the persistent registry, followed
        by bounded approach adaptation. If no pattern meets a
        threshold, no model is produced and that fact is recorded, not
        filled in."""
        params = state["model_params"]
        pre_existing_ids = {m["model_id"] for m in state["models"] if m.get("model_id")}
        candidates = model.generate_models(state["baseline"], state.get("metrics", {}), state.get("connections", []), params)
        registry, log, produced = model.reconcile_models(state["models"], candidates, state["baseline"], state.get("metrics", {}), run_date)
        state["models"] = registry
        # Outcome classification: this run is an inspection opportunity
        # for the models registered before it only if it brought in new
        # dots; re-reading the same data inspects nothing new. Each
        # model then carries its verification category (unverified,
        # verified_surviving, weakened, retired) and the run stores
        # the category counts as the outcome block.
        model.note_inspection_opportunities(registry, pre_existing_ids, stats["added"])
        for record in registry:
            record["verification_status"] = model.verification_status(record, run_date)
        state["outcome"] = {
            "unit": "verified surviving model",
            "as_of": run_date,
            "counts": model.verification_counts(registry, run_date),
        }
        for kind, detail, reason, before, after in log:
            record_evolution(kind, detail, reason, before, after)
        stats["models"] = sum(1 for m in registry if m["status"] == "active")
        if candidates:
            state["model_note"] = f"{len(candidates)} model pattern(s) met a generation threshold this run; {stats['models']} active in the registry."
        else:
            state["model_note"] = "No pattern met a generation threshold this run; no model was produced."

        # Approach adaptation: one step per run, inside the configured
        # floors and ceilings, always logged.
        adapt = evo_cfg["approach_adaptation"]
        rule_stats = state.setdefault("rule_stats", {})
        full_names = {"R1": "R1 entity_convergence", "R2": "R2 category_share_rise", "R3": "R3 long_thread"}
        primary_param = {"R1": "min_dots", "R2": "min_rise_points", "R3": "min_span_days"}
        for short, full in full_names.items():
            produced_n = produced.get(full, 0)
            rstats = rule_stats.setdefault(short, {"consecutive_zero": 0})
            if produced_n == 0:
                rstats["consecutive_zero"] += 1
                if rstats["consecutive_zero"] >= adapt["zero_model_runs_before_adjustment"]:
                    spec = evo_cfg["model_params"][short][primary_param[short]]
                    current = params[short][primary_param[short]]
                    new_value = max(spec["floor"], current - spec["step"])
                    if new_value < current:
                        params[short][primary_param[short]] = new_value
                        record_evolution(
                            "threshold adjusted",
                            f"{short} {primary_param[short]} lowered from {current} to {new_value}",
                            f"{full} produced zero models in {rstats['consecutive_zero']} consecutive runs; one step toward the floor of {spec['floor']}",
                            str(current), str(new_value))
                    rstats["consecutive_zero"] = 0
            else:
                rstats["consecutive_zero"] = 0
                rule_candidates = [c for c in candidates if c["rule"] == full]
                single = sum(1 for c in rule_candidates if c["distinct_sources"] == 1)
                share_single = single / len(rule_candidates)
                spec = evo_cfg["model_params"][short]["min_distinct_sources"]
                current = params[short]["min_distinct_sources"]
                if share_single > adapt["single_source_share_threshold"] and current < spec["ceiling"]:
                    params[short]["min_distinct_sources"] = current + spec["step"]
                    record_evolution(
                        "threshold adjusted",
                        f"{short} min_distinct_sources raised from {current} to {current + spec['step']}",
                        f"{single} of {len(rule_candidates)} models from {full} this run rest on a single source (share {share_single:.2f}, threshold {adapt['single_source_share_threshold']})",
                        str(current), str(current + spec["step"]))

    def step_evolve():
        """Evolution step: source retirement, bounded rule promotion,
        and gap measurement, in that order."""
        if source_run_stats:
            for entry in evolution.update_source_states(state, source_run_stats, evo_cfg, _utcnow().isoformat(timespec="seconds")):
                state["evolution_log"].append(entry)
                run_entries.append(entry)
        processed = classify_stats["processed"]
        if processed > 0:
            share = 100.0 * classify_stats["unclassified"] / processed
            threshold = evo_cfg["promotion"]["unclassified_share_threshold_percent"]
            if share > threshold:
                new_rule, info = evolution.mine_promotion(state["unclassified"], rules, evo_cfg, run_date)
                if new_rule is not None:
                    rules["categories"].append(new_rule)
                    rules["version"] = int(rules.get("version", 1)) + 1
                    rules_path = project_root / "config" / "rules.json"
                    tmp = rules_path.with_suffix(".json.tmp")
                    with open(tmp, "w", encoding="utf-8") as fh:
                        json.dump(rules, fh, indent=1, ensure_ascii=False, sort_keys=True)
                    tmp.replace(rules_path)
                    record_evolution(
                        "rule promoted",
                        f"Rule 'Promoted: {info['keyword']}' added to config/rules.json (ruleset version {rules['version']}); it would code {info['would_code']} of {info['unclassified_count']} unclassified items",
                        f"Unclassified share this run was {share:.1f}% ({classify_stats['unclassified']} of {processed} processed), above the {threshold}% promotion threshold",
                        f"ruleset version {rules['version'] - 1}", f"ruleset version {rules['version']}")
                else:
                    raise_open_item(
                        "Rule promotion attempted but no candidate qualified", "baseline-agent", "",
                        f"Unclassified share this run was {share:.1f}%, above the {threshold}% threshold. {info['reason']}.")
        state["gap"] = evolution.compute_gap(state, goal.get("target_state", {}))
        stats["gap_unmet"] = state["gap"].get("unmet_count", 0)

    def step_write():
        workbook.save_state(output_dir, state)
        workbook.render_workbook(output_dir, state, rules)
        workbook.render_csvs(output_dir, state, rules)

    step_functions = {
        "collect": step_collect,
        "extra_sources": step_extra_sources,
        "classify": step_classify,
        "enrich": step_enrich,
        "quant": step_quant,
        "qual": step_qual,
        "connect": step_connect,
        "model": step_model,
        "evolve": step_evolve,
        "write": step_write,
    }

    # Initial feasibility: drop optional steps until the plan fits.
    if not planner.fit(plan, _utcnow(), drop_order):
        record_infeasible()

    for step in plan["steps"]:
        name = step["name"]
        if name == "write":
            break  # write always runs last, as the escalation path
        if stats["infeasible"]:
            step["status"] = "skipped"
            continue
        if step["status"] == "dropped":
            continue
        if not planner.fit(plan, _utcnow(), drop_order):
            record_infeasible()
            step["status"] = "skipped"
            continue
        if step["status"] == "dropped":  # dropped by the re-plan above
            continue
        step["status"] = "running"
        started = time.monotonic()
        step_functions[name]()
        step["actual_seconds"] = time.monotonic() - started
        step["status"] = "done"
        if name in ("collect", "extra_sources") and stats["failures"] > max_failures:
            stats["stop_reason"] = (
                f"Fetch failure budget exceeded ({stats['failures']} failures, limit {max_failures}). "
                "Classification skipped; collected state preserved."
            )
            stats["infeasible"] = True  # reuse the stop path: remaining steps are skipped

    write_step = next(s for s in plan["steps"] if s["name"] == "write")
    write_step["status"] = "running"
    started = time.monotonic()
    step_write()
    write_step["actual_seconds"] = time.monotonic() - started
    write_step["status"] = "done"

    stats["on_time"] = (not stats["infeasible"]) and _utcnow() <= deadline
    stats["plan"] = plan
    stats["deadline"] = deadline

    state = workbook.load_state(output_dir)
    state["change_log"].append(
        {
            "timestamp": _utcnow().isoformat(timespec="seconds"),
            "mode": mode,
            "goal": goal["objective"][:80],
            "deadline": deadline.isoformat(timespec="seconds"),
            "fetched": stats["fetched"],
            "added": stats["added"],
            "duplicates_skipped": stats["duplicates_skipped"],
            "open_items_raised": stats["open_items_raised"],
            "failures": stats["failures"],
            "steps_dropped": ", ".join(plan["dropped"]),
            "plan_vs_actual": planner.plan_vs_actual_text(plan),
            "on_time": "Yes" if stats["on_time"] else "No",
            "stop_reason": stats["stop_reason"],
            "connections": len(state.get("connections", [])),
            "models": len(state.get("models", [])),
            "metrics_summary": analyze.metrics_summary_text(state.get("metrics", {}))
            + ((" " + state["model_note"]) if state.get("model_note") else ""),
            "gap_unmet": state.get("gap", {}).get("unmet_count", 0),
            "gap_detail": ("Unmet: " + ", ".join(state.get("gap", {}).get("unmet", []))) if state.get("gap", {}).get("unmet") else ("All target conditions met" if state.get("gap") else ""),
        }
    )
    workbook.save_state(output_dir, state)
    workbook.render_workbook(output_dir, state, rules)
    workbook.render_csvs(output_dir, state, rules)
    workbook.render_gap_report(
        output_dir,
        state,
        goal,
        run_entries,
        evolution.next_run_plan_text(state.get("gap") or {}, evo_cfg, constraints.get("max_items_per_run", 60)),
        {
            "timestamp": _utcnow().isoformat(timespec="seconds"),
            "mode": mode,
            "deadline": deadline.isoformat(timespec="seconds"),
            "on_time": "Yes" if stats["on_time"] else "No",
        },
    )
    stats["gap_unmet"] = state.get("gap", {}).get("unmet_count", 0)

    # Documentation hook: regenerate this project's documentation set
    # (docs/generated/: BRD, PRD, SDD, TSD, TRACEABILITY) from the
    # configuration, code, tests, and the state this run just wrote.
    # Lazy import from the project root and fully guarded: documentation
    # generation is best-effort and must never break a run.
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "generate_docs", project_root / "generate_docs.py"
        )
        if spec is not None and spec.loader is not None:
            docs_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(docs_module)
            docs_module.generate_docs(project_root=project_root)
    except Exception:
        pass

    return stats
