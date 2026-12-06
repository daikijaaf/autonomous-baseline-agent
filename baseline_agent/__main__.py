"""Command line entry point.

Usage:
    python -m baseline_agent run --mode snapshot --deadline 2026-12-06T12:00:00Z
    python -m baseline_agent run --mode live --deadline 2026-12-06T12:00:00Z
    python -m baseline_agent run --mode snapshot --goal config/goal.json --output-dir /tmp/out
    python -m baseline_agent docs
    python -m baseline_agent reset

There is no schedule. A run starts from a goal spec and an absolute
deadline, given in the goal file or with --deadline.

The reset command restores the initial state a fresh clone starts
from: config/rules.json is replaced with the bundled initial ruleset
(config/rules.initial.json, version 1) and the accumulated output
state is removed, so the documented run sequence reproduces the
README's numbers from scratch.
"""

import argparse
import shutil
import sys
from pathlib import Path

from . import planner
from .run import run_pipeline


def main(argv=None):
    parser = argparse.ArgumentParser(prog="baseline_agent")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="Run one goal-driven collection cycle")
    run_parser.add_argument("--mode", choices=["snapshot", "live"], required=True)
    run_parser.add_argument("--goal", default=None, help="Goal spec JSON (default: <project>/config/goal.json)")
    run_parser.add_argument("--deadline", default=None, help="Absolute deadline, ISO 8601 (overrides the goal file)")
    run_parser.add_argument("--output-dir", default=None, help="Output directory (default: <project>/output)")
    sub.add_parser("docs", help="Regenerate the documentation set in docs/generated/ (same as: python generate_docs.py)")
    reset_parser = sub.add_parser("reset", help="Restore the initial state: bundled v1 ruleset and an empty output directory")
    reset_parser.add_argument("--output-dir", default=None, help="Output directory to clear (default: <project>/output)")
    args = parser.parse_args(argv)

    project_root = Path(__file__).resolve().parent.parent

    if args.command == "reset":
        initial = project_root / "config" / "rules.initial.json"
        target = project_root / "config" / "rules.json"
        shutil.copyfile(initial, target)
        output_dir = Path(args.output_dir) if args.output_dir else project_root / "output"
        removed = []
        if output_dir.exists():
            for child in sorted(output_dir.iterdir()):
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
                removed.append(child.name)
        print(f"Restored {target} from {initial} (ruleset version 1).")
        print(f"Cleared {output_dir}: {', '.join(removed) if removed else 'already empty'}.")
        return 0

    if args.command == "docs":
        import importlib.util

        spec = importlib.util.spec_from_file_location("generate_docs", project_root / "generate_docs.py")
        docs_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(docs_module)
        for path in docs_module.generate_docs(project_root=project_root):
            print(path)
        return 0
    output_dir = Path(args.output_dir) if args.output_dir else project_root / "output"
    goal_path = Path(args.goal) if args.goal else None

    stats = run_pipeline(args.mode, project_root, output_dir, goal_path=goal_path, deadline=args.deadline)
    plan = stats["plan"]
    print(f"Backward plan (deadline {stats['deadline'].isoformat(timespec='seconds')}, buffer {plan['buffer_seconds']:.0f}s):")
    print(planner.format_plan(plan))
    print(
        "mode={mode} fetched={fetched} added={added} duplicates={duplicates_skipped} "
        "open_items={open_items_raised} failures={failures} connections={connections} models={models} "
        "uncoded={uncoded} on_time={on_time} stop_reason={stop_reason!r}".format(
            mode=args.mode, **{k: stats[k] for k in ("fetched", "added", "duplicates_skipped", "open_items_raised", "failures", "connections", "models", "uncoded", "on_time", "stop_reason")}
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
