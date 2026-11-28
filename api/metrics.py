"""Bounded-cardinality Prometheus metrics for jobs, queue and stage timings."""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import json
from typing import Any

def render_metrics(jobs:list[dict[str,Any]],queue:dict[str,Any]|None=None)->str:
    statuses=Counter(j.get("status","unknown") for j in jobs)
    lines=["# HELP cdci_jobs_total Jobs by current status.","# TYPE cdci_jobs_total gauge"]
    for status,count in sorted(statuses.items()):
        safe="".join(c for c in status if c.isalnum() or c in "_-")
        lines.append(f'cdci_jobs_total{{status="{safe}"}} {count}')
    queue=queue or {}
    values={
      "cdci_queue_depth":("Current queued jobs.",queue.get("queued",0)),
      "cdci_running_jobs":("Currently running jobs.",queue.get("running",0)),
      "cdci_expired_worker_leases":("Running jobs with expired leases.",queue.get("expired_leases",0)),
      "cdci_queue_oldest_age_seconds":("Age of oldest queued job.",queue.get("oldest_queued_seconds",0)),
      "cdci_queue_wait_seconds_sum":("Sum of queued job wait ages.",queue.get("queue_wait_seconds_sum",0)),
      "cdci_worker_heartbeat_age_seconds_max":("Maximum observed worker heartbeat age.",queue.get("worker_heartbeat_age_seconds_max",0))}
    for name,(help_text,value) in values.items():
        lines.extend([f"# HELP {name} {help_text}",f"# TYPE {name} gauge",f"{name} {float(value):.3f}"])
    durations=[]
    for job in jobs:
        path=Path(job["workspace"])/"events.jsonl"
        if not path.exists():continue
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                item=json.loads(line)
                if item.get("event")=="stage.finished":durations.append(float(item.get("duration_seconds",0)))
        except (OSError,ValueError,TypeError):continue
    lines += ["# HELP cdci_stage_duration_seconds_count Count of stage durations.",
      "# TYPE cdci_stage_duration_seconds_count gauge",f"cdci_stage_duration_seconds_count {len(durations)}",
      "# HELP cdci_stage_duration_seconds_sum Sum of stage durations.",
      "# TYPE cdci_stage_duration_seconds_sum gauge",f"cdci_stage_duration_seconds_sum {sum(durations):.3f}"]
    return "\n".join(lines)+"\n"
