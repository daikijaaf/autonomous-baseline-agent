"""Goal-backward planning.

The agent is not time-triggered. A run starts from a goal spec and an
absolute deadline. The planner works backward from the deadline:
subtract the buffer, then each step's estimated duration in reverse
order, to get the latest start and latest finish for every step.

During execution the plan is recomputed from the current time whenever
variance appears. Optional steps are dropped in the goal's defined
drop order until the remaining plan fits. If even the required steps
no longer fit, the plan is infeasible: the caller stops and records
the infeasibility, with the needed and available seconds, as an open
item instead of delivering late or guessing.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


def parse_deadline(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def load_goal(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def make_plan(goal, deadline):
    steps = []
    for spec in goal["steps"]:
        steps.append(
            {
                "name": spec["name"],
                "estimate_seconds": float(spec["estimate_seconds"]),
                "required": bool(spec["required"]),
                "status": "pending",
                "actual_seconds": None,
                "latest_start": None,
                "latest_finish": None,
            }
        )
    plan = {
        "deadline": deadline,
        "buffer_seconds": float(goal.get("buffer_seconds", 0)),
        "steps": steps,
        "dropped": [],
    }
    recompute(plan)
    return plan


def pending_steps(plan):
    return [s for s in plan["steps"] if s["status"] == "pending"]


def recompute(plan):
    """Assign latest start and finish to every pending step, working
    backward from the deadline minus the buffer."""
    cursor = plan["deadline"] - timedelta(seconds=plan["buffer_seconds"])
    for step in reversed(pending_steps(plan)):
        step["latest_finish"] = cursor
        step["latest_start"] = cursor - timedelta(seconds=step["estimate_seconds"])
        cursor = step["latest_start"]


def required_seconds(plan):
    total = plan["buffer_seconds"]
    for step in pending_steps(plan):
        if step["required"]:
            total += step["estimate_seconds"]
    return total


def fit(plan, now, drop_order):
    """Recompute the plan from now. Drop optional pending steps, in the
    goal's drop order, until the remaining steps fit before the
    deadline. Return True when the remaining plan is feasible."""
    while True:
        remaining = pending_steps(plan)
        if not remaining:
            return True
        recompute(plan)
        if now <= remaining[0]["latest_start"]:
            return True
        target = None
        for name in drop_order:
            for step in remaining:
                if step["name"] == name and not step["required"]:
                    target = step
                    break
            if target is not None:
                break
        if target is None:
            optional = [s for s in remaining if not s["required"]]
            if not optional:
                return False
            target = optional[0]
        target["status"] = "dropped"
        plan["dropped"].append(target["name"])


def plan_vs_actual_text(plan):
    parts = []
    for step in plan["steps"]:
        if step["status"] == "dropped":
            parts.append(f"{step['name']}: DROPPED")
        elif step["actual_seconds"] is not None:
            parts.append(f"{step['name']}: est {step['estimate_seconds']:.0f}s, actual {step['actual_seconds']:.1f}s")
        else:
            parts.append(f"{step['name']}: NOT RUN")
    return "; ".join(parts)


def format_plan(plan):
    lines = []
    for step in plan["steps"]:
        ls = step["latest_start"].strftime("%H:%M:%S") if step["latest_start"] else "-"
        lf = step["latest_finish"].strftime("%H:%M:%S") if step["latest_finish"] else "-"
        actual = f"{step['actual_seconds']:.1f}s" if step["actual_seconds"] is not None else "-"
        lines.append(
            f"  {step['name']:<15} est {step['estimate_seconds']:>6.0f}s  latest start {ls}  "
            f"latest finish {lf}  actual {actual:>8}  {step['status']}"
        )
    return "\n".join(lines)
