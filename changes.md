# Change record

Every change to this project, with the outcome metrics before and after. The unit of outcome is the **verified surviving model** (see the README's outcome section). The machine-readable version of this record is [changes.json](changes.json).

## Before 2026-12-06: no record

No change record was kept while the project was first built and demonstrated (the initial ruleset, the six demonstration runs, and the ruleset's evolution to version 3 through two agent rule promotions). The agent's own Evolution Log (in the workbook) records what the agent changed about itself, but no before/after outcome comparison exists for the human-side changes of that period, and none is reconstructed here.

## 2026-12-06: classification fix and ruleset reset

- **Change.** The generic announcement verbs "introducing" and "releasing" were removed as standalone keywords of the Model Release category and replaced with keyword groups (the verb plus a model term, all required). The ruleset was reset to its initial state (version 1, the six human-written categories); the initial ruleset is bundled as `config/rules.initial.json`, and `python -m baseline_agent reset` restores it and clears the output state.
- **Reason.** External evaluation reproduced the defect: items whose only Model Release signal was the word "introducing" were classified as model releases. Separately, the committed ruleset had already evolved to version 3, so a fresh clone could not reproduce the README's Run A numbers.
- **Before / after, measured.** Over all 2,465 saved feed items, toggling only the generic-verb handling on the same ruleset: items classified Model Release fell from 387 to 225. Of the 162 removed, 86 became unclassified (open items), 47 moved to Product and Platform, 4 to Industry Analysis, and 25 fell through to lower-priority agent-promoted rules. The pre-fix rules reproduce all 75 previously committed dot categories exactly (0 mismatches), which validates the comparison. Under the fixed rules, 5 of those 75 dots change category, and none of the 5 is a model release:
  - "Introducing AlphaProof Code: a breakthrough in verifying complex software at depth" (DeepMind Blog): Model Release → Product and Platform
  - "New in AWS Quick: More capable flows, an updated web experience, and agents that work together" (AWS Machine Learning Blog): Model Release → Product and Platform
  - "Introducing managed cluster extensions for observability and user management in Amazon SageMaker HyperPod Slurm" (AWS Machine Learning Blog): Model Release → Product and Platform
  - "Introducing Amazon SageMaker HyperPod Global Inference Gateway: One endpoint across Regions and clusters" (AWS Machine Learning Blog): Model Release → unclassified (open item)
  - "Introducing enhanced infrastructure observability in Amazon SageMaker HyperPod" (AWS Machine Learning Blog): Model Release → unclassified (open item)

## 2026-12-06: reproducibility restored and verified

- **Change.** From the initial state (after `reset`), the documented six-run snapshot sequence (A, A2, B, C, D1, D2) was executed twice, once in the project and once in a clean copy. Both passes produced identical numbers.
- **Measured.** Run A: fetched 2,431, added 44, 16 open items, 61 connections, 2 active models, gap 0 unmet. Run A2: fetched 1,503, added 0, 60 duplicates. Run B: fetched 1,503, added 0, 0 active models, gap 1 unmet. Run C: infeasible, 1 open item. Run D1: fetched 2,411, added 0, gap 6 unmet. Run D2: fetched 962, added 29, 30 open items, 126 connections, 24 active models, gap 4 unmet. Final state: 73 dots, 126 connections, 26 registered models, 47 open items, 46 evolution log entries.

## 2026-12-06: outcome classification (verified surviving models)

- **Change.** Every registered model now carries one of four verification categories (unverified, verified_surviving, weakened, retired), computed in `baseline_agent/model.py`, stored per model, shown in the Model sheet, and summarized as the outcome block in state and in the gap report. An inspection opportunity is counted only for a run after registration that brought in new dots; re-reading the same data never counts. The goal spec was rewritten in outcome language; its target_state keys and values, steps, constraints, and sources are unchanged.
- **Measured after.** 26 registered models: verified_surviving 0, unverified 24, weakened 0, retired 2. All 24 active models were registered on 2026-12-06 (Run D2) and have had zero inspection opportunities since; zero verified outcomes is the honest current value, not a counting defect.

## 2026-12-06: first live collection run

- **Change.** One live run was executed and recorded (full record in `output/live-runs.md`).
- **Measured.** 2026-12-06T06:31:36+00:00, mode live, source: Hugging Face Blog RSS (the only goal source still active). 928 items fetched, 25 processed (per-source cap), 25 duplicates skipped, 0 new dots, 0 failures, on time.

## 2026-12-06: test CI and tests

- **Change.** `.github/workflows/test.yml` added (Python 3.12, unittest discover), matching the other lab projects. The test suite grew from 10 to 21 tests: verification categories, inspection counting including the re-read rule, keyword groups, the bundled initial ruleset, and a pipeline-level check that snapshot re-runs stamp categories without counting as inspections.
- **Measured.** All 21 tests pass locally. CI run status is not claimed until the workflow has run on GitHub.

## 2026-12-06: verification definition tightened (evaluation-side change)

- **Change.** The days-only path to verified_surviving was removed. A model is now verified_surviving only after at least 3 inspection opportunities (later runs that brought in new dots) since registration, with its falsifier never met. Elapsed time alone never verifies. `VERIFICATION_MIN_DAYS` and the elapsed-days branch were removed from `baseline_agent/model.py`; the definition text was updated in the README (intro, verification category paragraph, outcome tier 1, the C12 eight-item table, limitations), `config/goal.json`, the workbook Model sheet description, and the generated docs. Approver: Jeff (decision delegated on 2026-12-06, requirements v2.6).
- **Reason.** Claude's review pointed out the hole: the alternative condition "at least 14 days elapsed since registration" could be met without a single run taking place in that span, so a model would have become verified_surviving without its falsifier ever being checked. The rule was unified on inspection opportunities only rather than kept as a hybrid (some opportunities plus elapsed days), because time passing without new dots gives the falsifier nothing to be checked against, and a hybrid would keep a weaker form of the same hole.
- **Before / after, measured.** Current values are unchanged: recomputed from `output/state.json` under the new code, verified_surviving 0, unverified 24, weakened 0, retired 2. No model had reached the 14-day mark, so the removed path had never fired; under the old definition, all 24 active models would have flipped to verified_surviving on 2026-12-20 with zero inspections. Under the new definition the counts are still 0 / 24 / 0 / 2 when evaluated as of 2027-12-06. Tests: 21 → 22, all passing. The old test that pinned the 14-day path was replaced by two tests pinning the new rule (14 days or a year elapsed with 0 inspection opportunities stays unverified; elapsed time does not substitute for missing inspections at 2 opportunities). Note: `output/gap-report.md` and `output/baseline.xlsx` are the recorded outputs of the 2026-12-06 live run and still quote the goal text as configured at that run; they are run records, not definition surfaces, and were left unedited. They are regenerated under the new definition on the next run.
