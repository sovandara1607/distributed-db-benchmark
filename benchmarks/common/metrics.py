"""Latency tracking, Prometheus range queries, Pushgateway, and 20-field JSON/CSV export."""

from __future__ import annotations

import csv
import json
import math
import threading
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from .config import PROMETHEUS_URL, PUSHGATEWAY_URL

REQUIRED_FIELDS: Tuple[str, ...] = (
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


class LatencyTracker:
    """Thread-safe operation latency and error accumulator."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.read_latencies_ms: List[float] = []
        self.write_latencies_ms: List[float] = []
        self.errors: Counter[str] = Counter()

    def record_read(self, latency_ms: float) -> None:
        with self._lock:
            self.read_latencies_ms.append(latency_ms)

    def record_write(self, latency_ms: float) -> None:
        with self._lock:
            self.write_latencies_ms.append(latency_ms)

    def record_error(self, error_class: str) -> None:
        with self._lock:
            self.errors[error_class] += 1

    def merge(self, other: "LatencyTracker") -> None:
        with self._lock, other._lock:
            self.read_latencies_ms.extend(other.read_latencies_ms)
            self.write_latencies_ms.extend(other.write_latencies_ms)
            self.errors.update(other.errors)

    def summarize(self, duration_sec: float) -> Dict[str, Any]:
        with self._lock:
            all_lat = sorted(self.read_latencies_ms + self.write_latencies_ms)
            read_cnt = len(self.read_latencies_ms)
            write_cnt = len(self.write_latencies_ms)
            err_cnt = sum(self.errors.values())
            dur = max(duration_sec, 0.001)

            return {
                "read_count": read_cnt,
                "write_count": write_cnt,
                "read_tps": round(read_cnt / dur, 2),
                "write_tps": round(write_cnt / dur, 2),
                "avg_latency_ms": round(sum(all_lat) / len(all_lat), 3) if all_lat else 0.0,
                "p50_latency_ms": round(_percentile(all_lat, 50), 3),
                "p95_latency_ms": round(_percentile(all_lat, 95), 3),
                "p99_latency_ms": round(_percentile(all_lat, 99), 3),
                "error_count": err_cnt,
                "error_breakdown": dict(self.errors),
            }


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


class PrometheusClient:
    """Queries Prometheus range API for host resource telemetry over a benchmark window."""

    def __init__(self, base_url: str = PROMETHEUS_URL, timeout: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def query_range(self, expr: str, start_ts: float, end_ts: float, step: str = "5s") -> Optional[Dict[str, Any]]:
        try:
            resp = requests.get(
                f"{self.base_url}/api/v1/query_range",
                params={"query": expr, "start": start_ts, "end": end_ts, "step": step},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("status") == "success":
                return payload.get("data")
        except Exception:
            return None
        return None

    def collect_node_resources(
        self, start_ts: float, end_ts: float, snapshot_path: Optional[Path] = None
    ) -> Tuple[Optional[float], Optional[float]]:
        """Return (mean_cpu_pct, mean_memory_used_mb) across db_nodes, or (None, None)."""
        cpu_expr = '100 * (1 - avg by (node) (rate(node_cpu_seconds_total{mode="idle",role="db_node"}[30s])))'
        mem_expr = '(node_memory_MemTotal_bytes{role="db_node"} - node_memory_MemAvailable_bytes{role="db_node"}) / 1048576'

        cpu_data = self.query_range(cpu_expr, start_ts, end_ts)
        mem_data = self.query_range(mem_expr, start_ts, end_ts)

        if snapshot_path is not None:
            try:
                snapshot_path.parent.mkdir(parents=True, exist_ok=True)
                snapshot_path.write_text(
                    json.dumps({"start_ts": start_ts, "end_ts": end_ts, "cpu": cpu_data, "memory": mem_data}, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

        return _extract_series_mean(cpu_data), _extract_series_mean(mem_data)


def _extract_series_mean(data: Optional[Dict[str, Any]]) -> Optional[float]:
    if not data or not data.get("result"):
        return None
    vals: List[float] = []
    for series in data["result"]:
        for _, raw_v in series.get("values", []):
            try:
                v = float(raw_v)
                if not math.isnan(v) and not math.isinf(v):
                    vals.append(v)
            except (TypeError, ValueError):
                continue
    if not vals:
        return None
    return round(sum(vals) / len(vals), 2)


@dataclass
class ResultRecord:
    """Normalized 20-field result structure required by Section 8 & docs/methodology.md."""

    technology: str
    software_version: str
    db_engine_version: str
    server_configuration: str
    dataset_size_mb: float
    num_records: int
    concurrent_clients: int
    test_duration_sec: float
    network_conditions: str
    cpu_usage_pct: Optional[float]
    memory_usage_mb: Optional[float]
    read_tps: float
    write_tps: float
    avg_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    replication_delay_ms: Optional[float]
    recovery_time_sec: Optional[float]
    error_count: int
    data_consistency_result: str

    # Run identifiers and supplemental audit metadata
    test_id: str
    run_id: int
    timestamp_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    details: Dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        data = asdict(self)
        missing = [k for k in REQUIRED_FIELDS if k not in data]
        if missing:
            raise ValueError(f"ResultRecord missing required fields: {missing}")


def write_result_json(record: ResultRecord, raw_dir: Path) -> Path:
    record.validate()
    raw_dir.mkdir(parents=True, exist_ok=True)
    ts_slug = int(time.time())
    out_path = raw_dir / f"{record.technology}_{record.test_id}_run{record.run_id}_{ts_slug}.json"
    out_path.write_text(json.dumps(asdict(record), indent=2), encoding="utf-8")
    return out_path


def append_result_csv(record: ResultRecord, csv_path: Path) -> None:
    record.validate()
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["test_id", "run_id", "timestamp_utc", *REQUIRED_FIELDS]
    row = {k: getattr(record, k) for k in fieldnames}
    write_header = not csv_path.exists()
    with csv_path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        writer.writerow(row)


def push_to_pushgateway(record: ResultRecord, gateway_url: str = PUSHGATEWAY_URL) -> bool:
    """Push benchmark summary metrics to Prometheus Pushgateway for Grafana Dashboard 04."""
    lines = [
        f'bench_read_tps{{technology="{record.technology}",test_id="{record.test_id}"}} {record.read_tps}',
        f'bench_write_tps{{technology="{record.technology}",test_id="{record.test_id}"}} {record.write_tps}',
        f'bench_avg_latency_ms{{technology="{record.technology}",test_id="{record.test_id}"}} {record.avg_latency_ms}',
        f'bench_p95_latency_ms{{technology="{record.technology}",test_id="{record.test_id}"}} {record.p95_latency_ms}',
        f'bench_p99_latency_ms{{technology="{record.technology}",test_id="{record.test_id}"}} {record.p99_latency_ms}',
        f'bench_error_count{{technology="{record.technology}",test_id="{record.test_id}"}} {record.error_count}',
    ]
    if record.replication_delay_ms is not None:
        lines.append(
            f'bench_replication_delay_ms{{technology="{record.technology}",test_id="{record.test_id}"}} {record.replication_delay_ms}'
        )
    if record.recovery_time_sec is not None:
        lines.append(
            f'bench_recovery_time_seconds{{technology="{record.technology}",test_id="{record.test_id}"}} {record.recovery_time_sec}'
        )
    payload = "\n".join(lines) + "\n"
    try:
        resp = requests.post(
            f"{gateway_url.rstrip('/')}/metrics/job/edge_db_benchmark/instance/{record.technology}_{record.test_id}",
            data=payload,
            headers={"Content-Type": "text/plain; version=0.0.4"},
            timeout=3.0,
        )
        return resp.status_code < 300
    except Exception:
        return False
