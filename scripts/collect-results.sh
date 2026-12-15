#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
RAW_DIR="${1:-${ROOT_DIR}/results/raw}"
OUT_DIR="${2:-${ROOT_DIR}/results/processed}"

mkdir -p "$OUT_DIR"

python3 - "$RAW_DIR" "$OUT_DIR" <<'PY'
import csv
import glob
import json
import math
import os
import sys
from collections import defaultdict

raw_dir, out_dir = sys.argv[1], sys.argv[2]

REQUIRED_FIELDS = (
    "technology",
    "software_version",
    "db_engine_version",
    "server_configuration",
    "dataset_size_mb",
    "num_records",
    "concurrent_clients",
    "test_duration_sec",
    "network_conditions",
    "cpu_usage_pct",
    "memory_usage_mb",
    "read_tps",
    "write_tps",
    "avg_latency_ms",
    "p95_latency_ms",
    "p99_latency_ms",
    "replication_delay_ms",
    "recovery_time_sec",
    "error_count",
    "data_consistency_result",
)

NUMERIC_METRICS = (
    "cpu_usage_pct",
    "memory_usage_mb",
    "read_tps",
    "write_tps",
    "avg_latency_ms",
    "p95_latency_ms",
    "p99_latency_ms",
    "replication_delay_ms",
    "recovery_time_sec",
    "error_count",
)

records = []
for path in sorted(glob.glob(os.path.join(raw_dir, "*.json"))):
    if path.endswith("_prom.json"):
        continue
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not all(k in data for k in REQUIRED_FIELDS):
        continue
    records.append(data)

summary_csv = os.path.join(out_dir, "summary.csv")
agg_csv = os.path.join(out_dir, "aggregated_stats.csv")

summary_cols = ["test_id", "run_id", "timestamp_utc", *REQUIRED_FIELDS]
with open(summary_csv, "w", newline="", encoding="utf-8") as fh:
    writer = csv.DictWriter(fh, fieldnames=summary_cols)
    writer.writeheader()
    for r in records:
        writer.writerow({k: r.get(k) for k in summary_cols})

groups = defaultdict(list)
for r in records:
    groups[(r["technology"], r.get("test_id", "unknown"), r["network_conditions"], r["server_configuration"])].append(r)

agg_cols = ["technology", "test_id", "network_conditions", "server_configuration", "runs"]
for m in NUMERIC_METRICS:
    agg_cols.extend([f"{m}_mean", f"{m}_std", f"{m}_cv_pct", f"{m}_min", f"{m}_max"])

def stats(vals):
    clean = [float(v) for v in vals if v is not None]
    if not clean:
        return ("", "", "", "", "")
    n = len(clean)
    mean = sum(clean) / n
    var = sum((x - mean) ** 2 for x in clean) / (n - 1) if n > 1 else 0.0
    std = math.sqrt(var)
    cv = (std / mean * 100.0) if mean != 0 else 0.0
    return (round(mean, 3), round(std, 3), round(cv, 2), round(min(clean), 3), round(max(clean), 3))

with open(agg_csv, "w", newline="", encoding="utf-8") as fh:
    writer = csv.DictWriter(fh, fieldnames=agg_cols)
    writer.writeheader()
    for (tech, tid, net, cfg), items in sorted(groups.items()):
        row = {
            "technology": tech,
            "test_id": tid,
            "network_conditions": net,
            "server_configuration": cfg,
            "runs": len(items),
        }
        for m in NUMERIC_METRICS:
            mean, std, cv, vmin, vmax = stats([it.get(m) for it in items])
            row[f"{m}_mean"] = mean
            row[f"{m}_std"] = std
            row[f"{m}_cv_pct"] = cv
            row[f"{m}_min"] = vmin
            row[f"{m}_max"] = vmax
        writer.writerow(row)

print(f"Processed {len(records)} raw records -> {summary_csv} and {agg_csv}")
PY
