# autonomous-baseline-agent

An autonomous agent that builds and maintains a structured baseline of public AI industry developments in a fixed spreadsheet workbook. It collects public information, classifies it under explicit rules, structures it into the workbook, and logs what it could not resolve as open items instead of guessing. On top of the baseline it runs four analysis layers: quantitative metrics, qualitative coding, a connection layer that links the collected items to each other, and a modeling layer that turns patterns into structured hypotheses with falsifiers. It also measures the gap between its goal's target state and its measured state, and changes its own collection, rules, and thresholds in bounded, logged ways to close that gap.

The project's unit of outcome is the **verified surviving model**: a registered model that, after registration, has passed at least three inspection runs that brought in new dots, without ever meeting its falsifier. Elapsed time alone never verifies a model. Every registered model carries one of four verification categories (unverified, verified_surviving, weakened, retired). Dots, connections, and unverified models are inputs and intermediate indicators, not the outcome. See [Outcome](#outcome-what-counts-in-three-tiers) for the current values, stated plainly: as of the last run, 0 of 26 registered models are verified surviving.

The agent is goal-driven, not time-triggered. **There is no schedule.** No cron, no daily run, no fixed wake-up time. A run starts when a human gives it a goal and an absolute deadline. Two inputs drive each run: the deadline, from which the plan is derived backward, and the gap stored by the previous run, which decides the run's form (expanded, standard, or contracted collection).

Its only output is the workbook (`output/baseline.xlsx`), CSV mirrors of each sheet (`output/csv/`), its state file (`output/state.json`), and a gap report (`output/gap-report.md`). It sends no messages, publishes nothing, and writes nowhere else, with one designed exception: the bounded rule-promotion path may append one rule to `config/rules.json` (see Evolution).

## Sample output

The files in [`output/`](output/) are the genuine artifacts of the demonstration runs described below plus one live run, last written by the live run on 2026-12-06: [baseline.xlsx](output/baseline.xlsx) (73 baseline dots, 126 connections, 26 registered models, 47 evolution log entries), the [CSV mirrors](output/csv/), [state.json](output/state.json), the [gap report](output/gap-report.md) from that final run, and the [live collection record](output/live-runs.md). They are committed as the sample output of the project, not regenerated mock data.

## Concept: connecting the dots

This design takes its essence from Steve Jobs' 2005 Stanford commencement address ([Stanford News report and speech text](https://news.stanford.edu/stories/2005/06/steve-jobs-2005-graduation-address)). In his words: "You can't connect the dots looking forward; you can only connect them looking backwards." The mapping to this agent is direct:

- **Dots.** Each collected item is a dot. Collection is deliberately broad within the allowlist: at collection time most dots look unrelated, and the agent does not pretend otherwise. A dot is stored with its classification and its qualitative codes, nothing more.
- **Looking backwards.** Meaning is made afterwards, by looking backwards across the accumulated dots. That is what the connection layer does (shared entities, shared keywords across categories, threads over time) and what the modeling layer builds on it. Neither layer runs on a single new item; both recompute over the full accumulated baseline on every run.
- **Reasoning backwards from the end.** The planner applies the same idea to time: a run starts from the end (the goal and its deadline) and reasons backwards to the latest start of every step. The gap measurement applies it to state: the target state is defined first, the current state is measured against it, and behaviour follows from the difference.

## Operating model: goal-backward, gap-driven

Input is a goal spec (`config/goal.json`): objective, deadline, definition of done, deliverable, constraints, step estimates, a drop order for optional steps, and a target state (minimum dots, minimum dots per category, maximum uncoded share, minimum connections, minimum models, minimum distinct sources). The objective is stated as an outcome (models that survive verification); the target state holds the operational thresholds the gap is measured against. From the deadline, the planner subtracts the buffer and then each step's estimated duration, in reverse order, to compute the latest start and latest finish of every step. Execution tracks actual elapsed time against that plan. On variance, a step overrunning, a source slow or dead, the agent re-plans from the current time: optional steps are dropped in the defined order until the remaining plan fits. If even the required steps no longer fit, the run stops and the infeasibility is recorded as an open item with the needed and available seconds. The agent never delivers late silently and never guesses to fill a gap.

At the end of every run the agent computes the **gap**: for each target-state condition, the target, the measured current value, and whether it is met. The gap is stored in `state.json`, summarized in the Change Log, and written out in `output/gap-report.md`. The stored gap then shapes the next run's form (see Evolution): a large gap expands collection, a closed gap contracts it.

```
goal spec + deadline          stored gap from the previous run
        |                                  |
        v                                  v
backward plan (latest        form for this run: expanded,
start/finish per step)       standard, or contracted
        |                                  |
        +----------------+----------------+
                         v
collect -> extra sources (optional) -> classify -> enrich (optional)
  -> quant -> qual -> connect -> model -> evolve -> write
                         |
                         v
        gap recomputed and stored; gap-report.md written
```

Steps:

| Step | Required | Estimate | What it does |
| --- | --- | --- | --- |
| collect | yes | 120s | Fetch the active required sources from the allowlist (plus any reserve sources activated for this run) |
| extra_sources | no | 90s | Fetch the goal's optional sources (dropped second; collects nothing when the previous gap was closed) |
| classify | yes | 30s | Deduplicate, classify under the rules, summarize, attach qualitative codes |
| enrich | no | 60s | Fetch item pages for entries whose feed carried no text (dropped first) |
| quant | yes | 15s | Quantitative metrics over the full accumulated baseline, with deltas against the previous run |
| qual | yes | 15s | Qualitative coding: make sure every dot carries its claim type, direction, entities, and keywords |
| connect | yes | 20s | Connection layer: link dots by shared entities, shared keywords across categories, and threads over time |
| model | yes | 20s | Modeling layer: generate threshold-based models and reconcile the persistent model registry |
| evolve | yes | 10s | Evolution: source retirement, bounded rule promotion, gap measurement |
| write | yes | 20s | Render workbook, CSVs, state, and gap report; always runs, it is the escalation path |

Buffer: 60s. Full plan: 460s. Required steps plus buffer: 310s.

## The four analysis layers

### Quantitative layer

Deterministic counts over all accumulated dots, recomputed every run and stored in `state.json` (latest block plus a per-run history): per-category counts and shares, counts by source, publication velocity (dots per ISO week, from the dots' own dates), keyword frequency across the corpus (top 15), claim-type and direction counts from the qualitative layer, the uncoded count and share, and deltas against the previous run's metrics (category share movement in percentage points, dot count change). A one-line summary of the latest metrics is written into each Change Log row.

### Qualitative layer

Rule-based coding, configured in `config/qualitative.json`, applied to each dot's title and summary (and its full text when the dot was collected in the current run). It is honest about being rule-based: there is no model behind it.

- **Claim type**, first match in priority order: funding_event, policy_move, result, announcement, case_study, opinion.
- **Direction**, coded only where a rule supports it: expansion or restriction; otherwise uncoded.
- **Entities**: extracted only from a configured list of 19 names (OpenAI, Anthropic, Google, Google DeepMind, Microsoft, Meta, NVIDIA, and similar).
- **Keywords**: matched from a configured vocabulary of 35 terms.

A dot that no claim-type rule covers is coded **uncoded** and counted. It is never silently forced into a code. In the final demonstration corpus, 28 of 73 dots (38.4%) are uncoded; most are Hacker News items whose feeds carry no text beyond the title.

### Connection layer

Computed by looking backwards across all dots, from their codes and keywords. Three kinds of connection, each recording its basis, the dots involved, and a strength (a count of shared signals):

- **shared_entity**: one configured entity appears in two or more dots. Strength is the number of dots sharing the entity.
- **shared_keywords_cross_category**: two dots in different categories share two or more analysis keywords. Strength is the number of shared keywords. Pairs are sorted by strength and capped at 100 so the sheet stays readable.
- **thread**: one configured entity appears in two or more dots at different times. The connection records the first and last dates and the span in days. Strength is the number of dots in the thread.

Output: the Connections sheet and `output/csv/connections.csv`, recomputed in full on every run.

### Modeling layer

From the quantitative metrics and the connections, the agent generates structured models under explicit, deterministic rules. There is no LLM and no free prose. Each model is a row with: a templated, evidence-bound statement; the underlying mechanism it claims (not just a correlation); the supporting dot count and their categories; the quantitative evidence (the metric values used); the qualitative evidence (the claim types among the supporting dots); counter-evidence and limits (for example single-source support, the corpus uncoded share, the window); and a falsifier, stating what future dots would weaken it.

Generation rules (thresholds are the agent's current parameters, initialized in `config/evolution.json` and adjustable only through the bounded approach-adaptation path):

- **R1 entity_convergence**: an entity appears in at least 3 dots across at least 2 categories, from at least 1 distinct source. Mechanism claimed: breadth across categories signals a widening programme, not a single announcement.
- **R2 category_share_rise**: a category's share of the corpus rises by at least 5.0 percentage points against the previous run's metrics (5.0 was the starting value; see the demonstration for how it moved). Mechanism claimed: a composition shift reflects reallocation of effort, a slower signal than volume.
- **R3 long_thread**: an entity thread spans at least 30 days (starting value). Mechanism claimed: persistence across a long window points to an underlying programme rather than a one-off event.

The rules deliberately privilege slow, structural signals (breadth, composition, persistence) over any single news event, and every model must name the mechanism it claims. If no pattern meets a threshold, no model is produced and that fact is logged in the Change Log; the agent does not invent one. **What this layer is and is not:** it is deterministic, rule- and threshold-based pattern detection over counts. It is not inference, not forecasting, and not an LLM. Models are hypotheses with falsifiers, not conclusions.

Models persist across runs in a registry (the Model sheet) with a status: active, weakened, or retired. On every run each registered model is re-checked against all current dots: new supporting dots reset its no-news counter, and a model whose falsifier condition is met becomes weakened, then retired when the condition is met again on a later run. Status changes are recorded in the Evolution Log with the evidence.

On top of the registry status, each model carries a **verification category**, the project's unit of outcome: **unverified**, **verified_surviving**, **weakened**, or **retired**. A model is verified_surviving only after enough genuine inspection opportunities since registration: at least 3 later runs in which new dots actually arrived, with its falsifier condition never met in that span. A run that adds no new dots is a re-read of the same data and never counts as an inspection opportunity; each model's opportunity count is stored with it and shown in the Model sheet. Elapsed time alone never verifies a model. This definition was tightened on 2026-12-06: an earlier version also treated 14 days elapsed since registration as sufficient on its own, which would have promoted a model to verified_surviving without a single inspection if the agent simply was not run. The rule was unified on inspection opportunities only, because time passing without new dots gives the falsifier nothing to be checked against, and a hybrid rule (some opportunities plus elapsed days) would keep a weaker form of the same hole. The tightening does not change the current values below: no registered model had reached the 14-day mark, so no model had been verified through the removed path.

## Outcome: what counts, in three tiers

Metrics are displayed in three tiers. Tier 1 is the outcome. Tier 2 holds the inputs to the cost per outcome. Tier 3 holds the breakdown and intermediate indicators. Usage counts (items fetched, runs, steps) are never the headline.

**Tier 1, the outcome: verified surviving models: 0** of 26 registered models (0%), as of 2026-12-06. Verification categories across the registry: unverified 24, verified_surviving 0, weakened 0, retired 2. The honest reason the count is zero: all 24 active models were registered on 2026-12-06 (Run D2, the last demonstration run) and have had zero inspection opportunities since registration. The two retired models (M-001, M-002) each accumulated 1 inspection opportunity (Run D2 brought in new dots after their registration) and are retired, not outcomes.

**Tier 2, cost-per-outcome inputs.** There is no LLM and no API spend anywhere in this project; the cost of a run is wall-clock time and fetched volume. Across the 7 runs recorded so far (6 snapshot, 1 live): 9,738 items fetched in total, 73 dots added. Cost per verified outcome is not yet computable, because the outcome count is 0; the inputs are recorded here so it can be computed the moment an outcome exists.

**Tier 3, breakdown and intermediate indicators.** 73 dots from 7 sources; 126 connections; 46 unclassified items held as open items; uncoded share 38.4% (28 of 73 dots); 47 self-changes in the Evolution Log.

The outcome unit, defined in the common format:

| Item | Definition |
| --- | --- |
| Unit name | Verified surviving model |
| How one unit is counted | One registered model whose verification category is verified_surviving. Counted once per model, in `state.json` (`outcome.counts`), in the gap report, and per model in the Model sheet's Verification Status column |
| Pass conditions | After registration: at least 3 later runs that brought in new dots (inspection opportunities); and the model's falsifier condition never met in that span (a falsifier hit moves the model to weakened, then retired, instead). Elapsed time alone never verifies a model (definition tightened 2026-12-06; see the verification category paragraph above) |
| Who or what judges | Deterministic code (`verification_status` in `baseline_agent/model.py`), recomputed on every run. No human or LLM judgment is involved in the classification itself; the generation thresholds and falsifiers it depends on are configuration, and changing them is a human decision |
| Denominator | All models in the registry: 26 at the current measurement |
| Excluded from the count | Dots (an input, reported in tier 3 and separately as "dots whose classification a human has confirmed", a metric that requires human confirmation work not yet done, so it is not reported with a value); weakened and retired models (reported in their own categories); models registered by the current run (they have had no inspection opportunity yet) |
| Prerequisite work | A model must first be registered by the modeling layer (a threshold pattern over accumulated dots), then at least 3 later runs must each bring in genuinely new dots while the model's falsifier is checked and never met |
| Current value | 0 verified surviving models (24 unverified, 0 weakened, 2 retired), as of 2026-12-06 |

## Evolution: closing the gap by changing itself

When the gap between the goal and the current state is large, the agent keeps collecting, changes its own form, and keeps evolving, through concrete, bounded, logged mechanisms only. All bounds live in `config/evolution.json`. Every self-change is recorded in the Evolution Log sheet (and `output/csv/evolution_log.csv`) with a timestamp, the kind of change, the detail, the reason (the gap or metric that triggered it), and before and after values where applicable. Nothing changes silently, and the agent never edits its own code.

### Gap measurement

At the end of every run: target minus current, per condition, met or unmet, stored in `state.json`, summarized in the Change Log (Gap Unmet and Gap Detail columns), and written into `output/gap-report.md` together with what the agent changed this run and what it plans to do next run and why. The gap, not a clock, drives everything below.

### Source activation and retirement

Sources have states in `state.json`: active, reserve, retired. The reserve pool is `config/source_candidates.json`: public AI-industry feeds, each fetch-tested when added. When the stored gap is large (3 or more target conditions unmet, or the uncoded share above its target), the next run activates reserve sources in pool order, up to a maximum of 8 active sources, and raises its item budget toward the ceiling of 120. Activation is recorded. A source that fails to fetch in 2 consecutive runs, or yields zero new dots in 3 consecutive runs, is retired and the retirement is recorded with the reason. The agent never invents a source outside the pool and never fetches a domain that is not in the allowlist or the pool; discovery beyond the pool is out of scope.

### Rule promotion (the one configuration write)

If the share of items in a run that matched no classification rule exceeds 20%, the evolve step mines the unclassified items for frequent keywords. A candidate rule is promoted into `config/rules.json` only when the keyword would code at least 3 unclassified items and does not collide with an existing category's keywords (neither as an exact keyword nor as a token inside one). The promoted rule is appended at the lowest priority, marked `promoted_by: agent` with the run date, and the ruleset version increments. If no candidate qualifies, an open item is raised instead. This is the only way rules change at run time, and the only file outside `output/` the agent may write. Because runs change `config/rules.json`, the initial ruleset (version 1) is bundled as `config/rules.initial.json`, and `python -m baseline_agent reset` restores it and clears the output state; the committed `config/rules.json` is that initial state.

### Approach adaptation

Model-generation thresholds adapt one step per run, between configured floors and ceilings, always logged. If a generation rule produces zero models in 2 consecutive runs, its primary threshold moves one step toward its floor (R1 min_dots floor 2, R2 min_rise_points floor 2.0, R3 min_span_days floor 14). If a rule's models in a run rest on a single source in more than half of cases, that rule's minimum distinct-source requirement rises by one, up to a ceiling of 3.

### Form change

Every run writes `output/gap-report.md`: goal, current state, gap per condition, what the agent changed about itself this run, and the plan for the next run. The next run's backward plan is derived from the deadline and the current gap: while the gap is large, the plan expands collection (more active sources, higher item budget up to the ceiling); as conditions are met, the plan contracts (optional sources collect nothing, the standard budget returns).

## Reproducing the demonstration

The demonstration below is a fixed sequence of snapshot runs from the initial state. To reproduce every number in it from a fresh clone:

```bash
pip install -r requirements.txt

# Restore the initial state: ruleset version 1 and an empty output/
python -m baseline_agent reset

# Run A, A2 (standard goal), then B and C, then D1 and D2 (evolution-demo goal).
# Each deadline is an absolute time; use a point the stated offset in the future.
python -m baseline_agent run --mode snapshot --deadline <now + 3600s>
python -m baseline_agent run --mode snapshot --deadline <now + 3600s>
python -m baseline_agent run --mode snapshot --deadline <now + 360s>
python -m baseline_agent run --mode snapshot --deadline <now + 120s>
python -m baseline_agent run --mode snapshot --goal config/goal.evolution-demo.json --deadline <now + 3600s>
python -m baseline_agent run --mode snapshot --goal config/goal.evolution-demo.json --deadline <now + 3600s>
```

This sequence was executed twice from the initial state on 2026-12-06 (once in this project, once in a clean copy) and produced identical numbers in both passes; those are the numbers below. The runs are deterministic: snapshot mode reads the saved feed responses in `fixtures/`, and nothing in the pipeline depends on the wall clock except the deadline arithmetic and the run dates recorded in the logs.

## Backward planning: demonstration runs

All runs use snapshot mode (saved feed responses, no network) against a fresh `output/` and differ only in the goal and deadline given. Actual durations are far below estimates because snapshot mode reads local files.

### Run A: feasible deadline (60 minutes), standard goal

Latest start times derived from the deadline (T = deadline): collect T-460s, extra_sources T-340s, classify T-250s, enrich T-220s, quant T-160s, qual T-145s, connect T-130s, model T-110s, evolve T-90s, write T-80s. Every step ran. Result: fetched 2,431 items, added 44 dots, raised 16 open items, computed 61 connections, registered 2 active models (R1 for ChatGPT and for OpenAI), finished on time. The unclassified share was 26.7% (16 of 60 processed), above the 20% promotion threshold, so the evolve step promoted the rule "Promoted: openai" (it would code 5 of the 16 unclassified items) and the ruleset went from version 1 to version 2. Gap at the end: 0 unmet conditions.

### Run A2: idempotency re-run (60 minutes)

Because Run A's gap was closed, this run contracted: the extra_sources step collected nothing, so fetched fell to 1,503. Added 0, duplicates skipped 60, on time. Gap-driven changes did not repeat: no second promotion (this run's unclassified share was 0, since every item was a duplicate), and no activation. Two approach adaptations did fire, each one bounded step: R2 min_rise_points 5.0 to 4.0 and R3 min_span_days 30 to 23, because both rules had produced zero models in two consecutive runs. Both models stayed active; the gap stayed closed.

### Run B: tight deadline (360 seconds)

The full plan needs 460s, so the re-plan dropped the optional steps in the defined order (enrich first, then extra_sources), leaving the required steps at 310s including buffer. The run completed on time with the reduced plan: fetched 1,503, added 0, 60 duplicates skipped. With no new dots for a second consecutive run, both R1 models met their falsifier (no new dots in two runs) and were weakened, and google_ai_blog was retired after yielding zero new dots in 3 consecutive runs. Gap at the end: 1 unmet condition (min_models, since weakened models no longer count as active).

### Run C: infeasible deadline (120 seconds)

The required steps need 310s including buffer; only 120s were available. The agent stopped before collecting anything, recorded an open item ("Goal infeasible: required steps need 310s including buffer, but only 119s remain before the deadline"), and wrote the workbook with that record. No partial baseline was produced and nothing was delivered late.

## Evolution demonstration: Runs D1 and D2

Runs D use the demonstration goal in `config/goal.evolution-demo.json`: the same pipeline against a deliberately tight target state (200 dots, 20 per category, uncoded share at most 10%, 150 connections, 5 models, 5 distinct sources), continuing from the state left by Runs A to C.

### Run D1: the gap opens (60 minutes)

Fetched 2,411 (google_ai_blog already retired), added 0, 60 duplicates. The two weakened models met their falsifier condition again and were retired. R2 and R3 each produced zero models for a second consecutive run, so their thresholds stepped down again: min_rise_points 4.0 to 3.0, min_span_days 23 to 16. The three remaining original sources (arxiv_cs_ai, hackernews, openai_blog) each reached zero new dots in 3 consecutive runs and were retired. Gap at the end, measured against the tight target: 6 of 6 conditions unmet. That stored gap is what drives Run D2.

### Run D2: the agent changes form (60 minutes)

The stored gap was large, so this run expanded before collecting anything: all three reserve sources (deepmind_blog, bair_blog, aws_ml_blog) were activated in pool order and the item budget rose from 60 to the ceiling of 120, each change logged. Collection then ran on the activated reserves plus huggingface_blog (the original sources being retired): fetched 962, added 29 new dots (BAIR Blog 10, AWS Machine Learning Blog 7, DeepMind Blog 7, Hugging Face Blog 5), raised 30 open items. Looking backwards over the enlarged corpus: connections rose from 61 to 126, and 24 new models entered the registry as active (R1 for 10 entities, R2 for 2 categories whose shares rose as the corpus composition changed, R3 for 12 entity threads, possible because the new dots widened the corpus window back to May 2026). The unclassified share this run was 50.8% (30 of 59 processed), so a second rule was promoted: "Promoted: amazon" (ruleset version 3), which would code 4 of the 46 unclassified items then on record. Gap at the end: 4 unmet conditions (min_dots 73 of 200, min_dots_per_category 3 of 20, uncoded share 38.4% against 10%, connections 126 of 150); min_models and min_distinct_sources (7) are now met. The full record of every self-change is in the Evolution Log: 47 entries across the seven runs recorded so far (26 model additions, 4 threshold adjustments, 4 source retirements, 3 source activations, 4 form changes, 2 rule promotions, 2 model weakenings, 2 model retirements).

## Live collection

The demonstration above is snapshot mode throughout. One live run has also been executed and is recorded in [`output/live-runs.md`](output/live-runs.md): on 2026-12-06T06:31:36+00:00 the agent fetched the Hugging Face Blog RSS feed over the network (928 items fetched, 25 processed under the per-source cap, 25 duplicates skipped, 0 new dots, 0 failures, on time). It was the only goal source still active: the four original required sources had been retired during the demonstration sequence. The run is row 7 of the Change Log (mode "live"), and the committed `output/gap-report.md` is the report that run wrote (gap against the standard goal: 0 unmet conditions). Until further live runs are recorded there, live collection is a single recorded instance, not a standing claim.

## Classification rules: the generic-verb fix (2026-12-06)

The Model Release category previously held the generic announcement verbs "introducing" and "releasing" as standalone keywords, so any item whose text merely said "introducing" was classified as a model release. The verbs are now keyword groups (verb plus a model term, all required), so they classify only together with a model signal. Measured before and after, over all 2,465 saved feed items, toggling only this handling on the same ruleset: items classified Model Release fell from 387 to 225; of the 162 removed, 86 became unclassified (open items), 47 moved to Product and Platform, 4 to Industry Analysis, and 25 fell through to lower-priority agent-promoted rules. Against the previously committed corpus, the old rules reproduce all 75 dot categories exactly, and under the fixed rules 5 of those dots change category, none of them a model release:

- "Introducing AlphaProof Code: a breakthrough in verifying complex software at depth" (DeepMind Blog): Model Release → Product and Platform
- "New in AWS Quick: More capable flows, an updated web experience, and agents that work together" (AWS Machine Learning Blog): Model Release → Product and Platform
- "Introducing managed cluster extensions for observability and user management in Amazon SageMaker HyperPod Slurm" (AWS Machine Learning Blog): Model Release → Product and Platform
- "Introducing Amazon SageMaker HyperPod Global Inference Gateway: One endpoint across Regions and clusters" (AWS Machine Learning Blog): Model Release → unclassified (open item)
- "Introducing enhanced infrastructure observability in Amazon SageMaker HyperPod" (AWS Machine Learning Blog): Model Release → unclassified (open item)

The full before/after record is in [changes.md](changes.md) and [changes.json](changes.json), which also record every other change from 2026-12-06 onward (changes from before that date have no record, and the file says so).

## Results: the final corpus

After Run D2 and the live run, the workbook in `output/` holds:

- **73 dots** from 7 sources: arXiv cs.AI 25, OpenAI News 14, BAIR Blog 10, AWS Machine Learning Blog 7, DeepMind Blog 7, Hacker News 5, Hugging Face Blog 5. Window: 2026-05-08 to 2026-12-06.
- **Categories**: Research Paper 20 (27.4%), Policy and Safety 18 (24.7%), Product and Platform 18 (24.7%), Model Release 10 (13.7%), Industry Analysis 4 (5.5%), Business and Funding 3 (4.1%).
- **Qualitative codes**: claim types result 12, announcement 15, case_study 9, policy_move 7, funding_event 2, uncoded 28 (38.4%). Direction: expansion 7, restriction 1, uncoded 65.
- **Velocity**: dots per ISO week ranges from 1 in the sparse spring weeks to 47 in 2026-W49; the spring dots come from the reserve blogs activated in Run D2, which is exactly the backfill the expansion was for.
- **126 connections**: 100 shared-keyword pairs across categories (the cap), 13 shared entities, 13 threads.
- **26 registered models**: 24 active, 2 retired, 0 weakened at the end of the live run. Verification categories: 24 unverified, 0 verified_surviving, 0 weakened, 2 retired (see Outcome).
- **47 open items**: 46 unclassified items and 1 infeasible goal.

## Workbook structure

`output/baseline.xlsx` has eight sheets, in this order:

| Sheet | Contents |
| --- | --- |
| Structure Map | The workbook's own structure: sections, what each sheet holds, update cadence, owner, and the approval boundary (what the agent may do alone, and what it must leave as an open item). It also describes the goal-backward, gap-driven operating model. |
| Baseline | The dots: date, title, source, URL, category, one-line extractive summary, status. Each dot's qualitative codes are kept in state. |
| Connections | Connections between dots: ID, type, basis, the dots involved, strength, and detail. |
| Model | The model registry: statement, underlying mechanism, status, supporting dots, categories, quantitative and qualitative evidence, counter-evidence and limits, falsifier, and the verification category with its inspection-opportunity count. |
| Evolution Log | Every self-change: timestamp, kind, detail, reason, before, after. Append only. |
| Classification Rules | The rules from `config/rules.json` rendered as a table: priority, category, definition, keywords (keyword groups shown with "(all required)"), sources. Agent-promoted rules are marked in their definition. |
| Open Items | Unresolved items with reason and date raised: unclassifiable items, failed sources, infeasible goals, failed promotions. |
| Change Log | One row per run: timestamp, mode, goal, deadline, fetched, added, duplicates skipped, open items raised, failures, steps dropped, plan versus actual per step, on time or not, stop reason, connection and model counts, a metrics summary, and the gap (unmet count and which conditions). |

## Sources

All sources are public, keyless, and allowlisted. The agent fetches nothing else. Two candidate feeds were dropped during setup because they did not resolve: the Microsoft AI blog feed (HTTP 410) and an Anthropic news feed URL (HTTP 404). The Meta AI blog URL returned an HTML page rather than a feed and was also dropped.

Active set (initial; states evolve per the rules above):

| Source | Type | Used as |
| --- | --- | --- |
| Hacker News API | JSON API, top stories filtered by keywords | required |
| arXiv cs.AI | Atom feed | required |
| OpenAI News | RSS | required |
| Google AI Blog | RSS | required |
| Hugging Face Blog | RSS | optional (extra_sources step) |

Reserve pool (`config/source_candidates.json`, fetch-tested 2026-12-06; an MIT News topic feed returned 404 and a VentureBeat category feed returned 429 and were dropped):

| Source | Type | Notes |
| --- | --- | --- |
| DeepMind Blog | RSS | Official Google DeepMind blog |
| BAIR Blog | RSS | Berkeley Artificial Intelligence Research blog; fixture trimmed to item descriptions |
| AWS Machine Learning Blog | RSS | Official AWS machine learning blog; fixture trimmed to item descriptions |

Classification rules live in `config/rules.json`. Rules are evaluated in ascending priority order and the first match wins; a rule matches on keywords in the title or text, on a keyword group (every keyword in the group must appear), or on the item's source. An item that matches no rule is never force-classified.

## Guardrails

- **Goal and deadline are human inputs.** The agent derives plans and may drop optional steps in the defined order. It may not move the deadline or edit the goal.
- **Bounded self-change.** Every self-change is bounded by `config/evolution.json` (thresholds, floors, ceilings, one step per run) and recorded in the Evolution Log. The agent never edits its own code. The only configuration write at run time is a promoted rule in `config/rules.json` through the promotion path.
- **Idempotent runs.** Deduplication by normalized URL and title hash, across all runs and within a run, with state in `output/state.json`. Re-running with the same inputs adds nothing (verified: Run A2 added 0 and skipped 60 duplicates).
- **Run budgets.** Max items per run (60 in the goal, up to the 120 ceiling when the gap is large) and a per-source cap, and a fetch failure budget. Exceeding the failure budget stops the run; the stop reason is written to the Change Log and Open Items.
- **Source failure isolation.** One dead feed does not kill the run; it is recorded and the run continues with the remaining sources.
- **No corruption on stop.** The workbook is rendered from state through a temporary file and replaced atomically, so a stopped run leaves the previous workbook intact plus its own record.
- **No outward action.** The agent never sends messages, never publishes, and never writes outside `output/` except the single designed promotion write to `config/rules.json`.

## Running locally

Requires Python 3.12 and the single dependency in `requirements.txt` (openpyxl). Everything else is the standard library.

```bash
pip install -r requirements.txt

# Restore the initial state (ruleset version 1, empty output/)
python -m baseline_agent reset

# Offline demo on the saved feed responses in fixtures/
python -m baseline_agent run --mode snapshot --deadline 2026-12-06T12:00:00Z

# The evolution demonstration goal (tight target state)
python -m baseline_agent run --mode snapshot --goal config/goal.evolution-demo.json --deadline 2026-12-06T12:00:00Z

# Live collection from the allowlisted feeds
python -m baseline_agent run --mode live --deadline 2026-12-06T12:00:00Z

# Tests (snapshot run, idempotency, infeasible goal, connections, models, gap, activation,
# retirement, promotion bounds, model status, verification categories, inspection counting,
# keyword groups, initial ruleset)
python -m unittest discover -s tests
```

The deadline is an absolute ISO 8601 time. It can also be set in `config/goal.json`; the `--deadline` flag overrides it. Each run prints its backward plan with latest start and finish per step, the actual durations, and the run totals. To reproduce the demonstration numbers in this README, follow [Reproducing the demonstration](#reproducing-the-demonstration) exactly: reset first, then the six runs in order.

## Launching a goal run on GitHub Actions

`.github/workflows/goal-run.yml` is a manual launch point, nothing more. It has no schedule trigger. From the Actions tab, "Run workflow" asks for the deadline (required), the mode, and an optional max-items override; the workflow installs the dependency, runs the agent toward that deadline, and commits any changes under `output/` back to the repository. The same run can be started from any shell with the CLI above. A separate workflow, `.github/workflows/test.yml`, runs the test suite on push and pull requests.

## Documentation (auto-generated)

This project carries its own documentation set, generated by the project itself rather than maintained as a separate standalone set. `generate_docs.py` at the project root (standard library only) reads the configuration, the code, the tests, and the stored output state, and writes the full set into `docs/generated/`:

- `docs/generated/BRD.md`: business requirements (objectives BO-1 to BO-4, scope, target state, measured state).
- `docs/generated/PRD.md`: product requirements (FR-01 to FR-18, NFR-1 to NFR-7, pipeline steps and configuration values).
- `docs/generated/SDD.md`: software design (modules, design decisions, data structures, stop paths).
- `docs/generated/TSD.md`: test specification (the parsed test inventory and the known test gaps).
- `docs/generated/TRACEABILITY.md`: the BO -> FR -> module -> test matrix, with test names verified against the test files at generation time and gaps stated honestly.

The set is regenerated automatically at the end of every run: `run_pipeline` in `baseline_agent/run.py` calls the generator through a guarded lazy import after the final workbook, CSV, state, and gap-report writes, so a documentation failure can never break a run. To regenerate it by hand:

```bash
python generate_docs.py
# or
python -m baseline_agent docs
```

Do not edit the files in `docs/generated/` by hand; edit `generate_docs.py` instead. Numbers in the generated documents come only from the configuration, output, and test files present at generation time; anything not measured is stated as unmeasured.

## Limitations

- Summaries are extractive: the first sentence or two of the item's own text. Items whose feed carries no text keep their title as the summary unless the enrich step runs in live mode.
- Classification and qualitative coding are keyword and source rules. They are auditable and predictable, and they will miss items that need semantic judgment; classification misses land in Open Items by design, and coding misses are counted as uncoded, but both rates depend on how well the keywords cover the feeds.
- The zero-new-dots retirement rule counts duplicate-only re-runs: in the demonstration, three snapshot re-runs retired every original source even though the feeds were healthy, because a re-run of the same fixtures can never yield new dots. On live feeds with fresh content this is the intended signal; on repeated snapshot runs it retires sources quickly. The retirements are logged with their reason either way.
- A retired model whose pattern later re-emerges is not resurrected; the pattern enters the registry again as a new model (this happened to the ChatGPT and OpenAI R1 models in Run D2, as M-005 and M-012, after M-001 and M-002 were retired in Run D1).
- Promoted rules are single keywords mined from titles and summaries. "Promoted: openai" and "Promoted: amazon" are crude instruments: they code residual items at the lowest priority, they cannot steal items from human-written rules, and they are marked and versioned, but they are not a substitute for a human-written category.
- Verification is young by construction: a model needs three later runs with genuinely new dots to become verified_surviving (elapsed time alone never counts, since the 2026-12-06 definition tightening), and the demonstration sequence compresses its runs into a single day over fixed fixtures, so no model in the committed output is verified yet. The count is reported as 0 rather than rounded up.
- Step estimates and model thresholds are static between adaptations. The planner re-plans on variance and the evolve step adapts thresholds one step per run, but neither learns continuously from past runs.
- The baseline depends on what the feeds publish and retain. Feeds that truncate history limit backfill. Snapshot fixtures age immediately; they demonstrate the pipeline and the evolution mechanics, not the current state of the industry.
- Direction coding is sparse by design (only 8 of 73 dots carry a direction) because most feed text does not state a direction a keyword rule can support.

## Next steps

- LLM classification and coding behind the same rules interface, with the rule result kept as a check, so semantic cases resolve without losing auditability.
- Estimates learned from the Change Log: replace static step estimates with observed durations per mode.
- Google Sheets as an additional output target using the same workbook structure (same eight sheets, same columns), for teams that review the baseline in Sheets.
- A watch mode that sleeps until the next derived checkpoint in the plan and re-plans on waking. Checkpoints would still come from the plan, never from a fixed schedule.

## License

MIT. See `LICENSE`.
