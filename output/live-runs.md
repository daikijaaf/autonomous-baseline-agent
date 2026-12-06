# Live collection runs

Records of runs in live mode (real fetches over the network, not the
saved snapshot fixtures). Snapshot demonstration runs are recorded in
the Change Log sheet of the workbook and in state.json alongside
these; only runs with mode "live" appear here.

## 2026-12-06 live run

- Fetched at: 2026-12-06T06:31:36+00:00 (15:31 JST), mode: live, goal: config/goal.json, deadline 60 minutes after start, finished on time.
- Source fetched: Hugging Face Blog RSS (https://huggingface.co/blog/feed.xml), the only goal source still active at that point: the four original required sources (Hacker News, arXiv cs.AI, OpenAI News, Google AI Blog) had been retired during the snapshot demonstration sequence, and the reserve blogs are not part of this goal. The stored gap from the evolution demonstration was large, so the run took the expanded form (max_items 120, logged in the Evolution Log); no reserve sources remained to activate.
- Counts: 928 items fetched from the feed; 25 processed (the per-source cap); 25 duplicates skipped; 0 new dots added; 0 open items raised; 0 fetch failures.
- Result: the baseline was unchanged (73 dots). Every processed item was already in the baseline from the snapshot fixtures, which is the expected outcome hours after the fixtures were captured. The run is recorded as row 7 of the Change Log (mode "live") in output/baseline.xlsx, output/csv/change_log.csv, and output/state.json, and output/gap-report.md is the report this run wrote (gap against the standard goal: 0 unmet conditions).
