#!/usr/bin/env python3
"""Generate comparison PNG charts (300 DPI) and Markdown tables from aggregated_stats.csv."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple


TECH_ORDER = ["pgedge", "couchdb", "cassandra", "tidb", "mariadb_galera"]
TECH_LABELS = {
    "pgedge": "pgEdge (Spock)",
    "couchdb": "CouchDB 3.5",
    "cassandra": "Cassandra 5.0",
    "tidb": "TiDB 8.5",
    "mariadb_galera": "MariaDB Galera",
}
TECH_COLORS = {
    "pgedge": "#1f77b4",
    "couchdb": "#d62728",
    "cassandra": "#9467bd",
    "tidb": "#ff7f0e",
    "mariadb_galera": "#2ca02c",
}


def load_rows(csv_path: Path) -> List[Dict[str, str]]:
    if not csv_path.exists():
        return []
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def fval(row: Dict[str, str], key: str) -> Optional[float]:
    raw = row.get(key, "")
    if raw in ("", None, "None"):
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def find_row(
    rows: List[Dict[str, str]],
    tech: str,
    test_id: str,
    network: str = "lan-1gbps-0ms",
) -> Optional[Dict[str, str]]:
    for r in rows:
        if r.get("technology") == tech and r.get("test_id") == test_id:
            if network in (r.get("network_conditions") or ""):
                return r
    for r in rows:
        if r.get("technology") == tech and r.get("test_id") == test_id:
            return r
    return None


def fmt_mean_sd(row: Optional[Dict[str, str]], metric: str) -> str:
    if row is None:
        return "—"
    m = fval(row, f"{metric}_mean")
    s = fval(row, f"{metric}_std")
    cv = fval(row, f"{metric}_cv_pct")
    if m is None:
        return "—"
    if s is None:
        return f"{m:.2f}"
    cv_txt = f" ({cv:.1f}%)" if cv is not None else ""
    return f"{m:.2f} ± {s:.2f}{cv_txt}"


def generate_markdown_tables(rows: List[Dict[str, str]], out_md: Path) -> None:
    lines: List[str] = [
        "# Aggregated Benchmark Summary Tables",
        "",
        "Values formatted as `Mean ± SD (CV%)` across repetitions.",
        "",
    ]

    sections: List[Tuple[str, str, List[Tuple[str, str]]]] = [
        (
            "Test 1: Single-Node Baseline (Mixed 70R/30W)",
            "test1_baseline_mixed",
            [
                ("Read TPS", "read_tps"),
                ("Write TPS", "write_tps"),
                ("Avg Latency (ms)", "avg_latency_ms"),
                ("P95 Latency (ms)", "p95_latency_ms"),
                ("CPU (%)", "cpu_usage_pct"),
                ("RAM (MB)", "memory_usage_mb"),
            ],
        ),
        (
            "Test 2: Replication Propagation",
            "test2_replication",
            [
                ("Replication Delay (ms)", "replication_delay_ms"),
                ("Sync Throughput (rec/s)", "write_tps"),
                ("Errors", "error_count"),
            ],
        ),
        (
            "Test 3: Distributed Non-Overlapping Writes",
            "test3_distributed_write",
            [
                ("Aggregate Write TPS", "write_tps"),
                ("Avg Latency (ms)", "avg_latency_ms"),
                ("P95 Latency (ms)", "p95_latency_ms"),
                ("P99 Latency (ms)", "p99_latency_ms"),
                ("Errors", "error_count"),
            ],
        ),
        (
            "Test 4: Conflict Resolution",
            "test4_conflict",
            [
                ("Write TPS", "write_tps"),
                ("P95 Latency (ms)", "p95_latency_ms"),
                ("Resolution Time (s)", "recovery_time_sec"),
                ("Errors / Aborts", "error_count"),
            ],
        ),
        (
            "Test 6: Post-Partition Recovery",
            "test6_recovery",
            [
                ("Recovery Time (s)", "recovery_time_sec"),
                ("CPU (%)", "cpu_usage_pct"),
                ("RAM (MB)", "memory_usage_mb"),
                ("Errors", "error_count"),
            ],
        ),
    ]

    for title, tid, cols in sections:
        lines.append(f"## {title}")
        lines.append("")
        header = "| Technology | Runs | " + " | ".join(c[0] for c in cols) + " |"
        sep = "| :--- | :---: | " + " | ".join(":---:" for _ in cols) + " |"
        lines.extend([header, sep])
        for tech in TECH_ORDER:
            row = find_row(rows, tech, tid)
            runs = row.get("runs", "0") if row else "0"
            vals = " | ".join(fmt_mean_sd(row, c[1]) for c in cols)
            lines.append(f"| {TECH_LABELS[tech]} | {runs} | {vals} |")
        lines.append("")

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines), encoding="utf-8")


def _bar_chart(
    plt,
    title: str,
    ylabel: str,
    series: List[Tuple[str, List[float], List[float]]],
    out_path: Path,
) -> None:
    import numpy as np

    fig, ax = plt.subplots(figsize=(10, 5.5), dpi=300)
    x = np.arange(len(TECH_ORDER))
    n_series = len(series)
    width = 0.72 / max(1, n_series)

    for idx, (label, means, stds) in enumerate(series):
        offset = (idx - (n_series - 1) / 2.0) * width
        bars = ax.bar(x + offset, means, width, yerr=stds, capsize=4, label=label, alpha=0.9)
        for bar, val in zip(bars, means):
            if val > 0:
                ax.text(
                    bar.get_x() + bar.get_width() / 2.0,
                    bar.get_height(),
                    f"{val:.1f}",
                    ha="center",
                    va="bottom",
                    fontsize=8,
                )

    ax.set_title(title, fontsize=13, fontweight="bold", pad=12)
    ax.set_ylabel(ylabel, fontsize=11)
    ax.set_xticks(x)
    ax.set_xticklabels([TECH_LABELS[t] for t in TECH_ORDER], rotation=15, ha="right")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    if n_series > 1:
        ax.legend()
    fig.tight_layout()
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def generate_charts(rows: List[Dict[str, str]], charts_dir: Path) -> List[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    charts_dir.mkdir(parents=True, exist_ok=True)
    created: List[Path] = []

    def extract(test_id: str, metric: str) -> Tuple[List[float], List[float]]:
        means, stds = [], []
        for t in TECH_ORDER:
            r = find_row(rows, t, test_id)
            m = fval(r, f"{metric}_mean") if r else None
            s = fval(r, f"{metric}_std") if r else None
            means.append(m if m is not None else 0.0)
            stds.append(s if s is not None else 0.0)
        return means, stds

    # 1. Write Throughput
    p1 = charts_dir / "01_write_throughput.png"
    m_t1, s_t1 = extract("test1_baseline_write", "write_tps")
    m_t3, s_t3 = extract("test3_distributed_write", "write_tps")
    _bar_chart(
        plt,
        "Write Throughput Comparison (Test 1 Single-Node vs Test 3 Distributed)",
        "Write TPS",
        [("Test 1 (Single-Node Write)", m_t1, s_t1), ("Test 3 (3-Node Distributed)", m_t3, s_t3)],
        p1,
    )
    created.append(p1)

    # 2. Read Throughput
    p2 = charts_dir / "02_read_throughput.png"
    m_r1, s_r1 = extract("test1_baseline_read", "read_tps")
    m_rm, s_rm = extract("test1_baseline_mixed", "read_tps")
    _bar_chart(
        plt,
        "Read Throughput Comparison (Test 1 Read-Only vs Mixed 70R/30W)",
        "Read TPS",
        [("Test 1 (Read-Only)", m_r1, s_r1), ("Test 1 (Mixed 70R/30W)", m_rm, s_rm)],
        p2,
    )
    created.append(p2)

    # 3. Replication Latency
    p3 = charts_dir / "03_replication_latency.png"
    m_rep, s_rep = extract("test2_replication", "replication_delay_ms")
    _bar_chart(
        plt,
        "Cross-Node Replication Propagation Delay (Test 2)",
        "Mean Delay (ms)",
        [("Replication Delay (ms)", m_rep, s_rep)],
        p3,
    )
    created.append(p3)

    # 4. Resource Consumption (CPU % & Memory MB)
    p4 = charts_dir / "04_resource_consumption.png"
    m_cpu, s_cpu = extract("test3_distributed_write", "cpu_usage_pct")
    m_mem, s_mem = extract("test3_distributed_write", "memory_usage_mb")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5), dpi=300)
    labels = [TECH_LABELS[t] for t in TECH_ORDER]
    colors = [TECH_COLORS[t] for t in TECH_ORDER]
    ax1.bar(labels, m_cpu, yerr=s_cpu, capsize=4, color=colors, alpha=0.9)
    ax1.set_title("Mean CPU Utilization (Test 3)", fontweight="bold")
    ax1.set_ylabel("CPU (%)")
    ax1.tick_params(axis="x", rotation=20)
    ax1.grid(axis="y", linestyle="--", alpha=0.4)

    ax2.bar(labels, m_mem, yerr=s_mem, capsize=4, color=colors, alpha=0.9)
    ax2.set_title("Mean RAM Usage (Test 3)", fontweight="bold")
    ax2.set_ylabel("Memory (MB)")
    ax2.tick_params(axis="x", rotation=20)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    fig.savefig(p4, dpi=300)
    plt.close(fig)
    created.append(p4)

    # 5. Recovery Time
    p5 = charts_dir / "05_recovery_time.png"
    m_rec, s_rec = extract("test6_recovery", "recovery_time_sec")
    _bar_chart(
        plt,
        "Post-Partition Recovery Time (Test 6)",
        "Recovery Time (seconds)",
        [("Recovery Duration (s)", m_rec, s_rec)],
        p5,
    )
    created.append(p5)

    # 6. Scalability (1 vs 2 vs 3 nodes)
    p6 = charts_dir / "06_scalability_1_2_3_nodes.png"
    fig, (ax_tps, ax_lat) = plt.subplots(1, 2, figsize=(12, 5), dpi=300)
    node_counts = [1, 2, 3]
    scale_ids = ["test7_scale_1n_mixed", "test7_scale_2n_mixed", "test7_scale_3n_mixed"]
    for t in TECH_ORDER:
        tps_vals, lat_vals = [], []
        for sid in scale_ids:
            r = find_row(rows, t, sid)
            rt = (fval(r, "read_tps_mean") or 0.0) if r else 0.0
            wt = (fval(r, "write_tps_mean") or 0.0) if r else 0.0
            p95 = (fval(r, "p95_latency_ms_mean") or 0.0) if r else 0.0
            tps_vals.append(rt + wt)
            lat_vals.append(p95)
        ax_tps.plot(node_counts, tps_vals, marker="o", label=TECH_LABELS[t], color=TECH_COLORS[t], linewidth=2)
        ax_lat.plot(node_counts, lat_vals, marker="s", label=TECH_LABELS[t], color=TECH_COLORS[t], linewidth=2)

    ax_tps.set_title("Test 7 Scalability: Aggregate TPS", fontweight="bold")
    ax_tps.set_xlabel("Participating Nodes")
    ax_tps.set_ylabel("Combined Read + Write TPS")
    ax_tps.set_xticks(node_counts)
    ax_tps.grid(True, linestyle="--", alpha=0.4)
    ax_tps.legend(fontsize=8)

    ax_lat.set_title("Test 7 Scalability: P95 Latency", fontweight="bold")
    ax_lat.set_xlabel("Participating Nodes")
    ax_lat.set_ylabel("P95 Latency (ms)")
    ax_lat.set_xticks(node_counts)
    ax_lat.grid(True, linestyle="--", alpha=0.4)
    fig.tight_layout()
    fig.savefig(p6, dpi=300)
    plt.close(fig)
    created.append(p6)

    return created


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate benchmark comparison charts and Markdown tables.")
    parser.add_argument("--agg-csv", default="results/processed/aggregated_stats.csv")
    parser.add_argument("--charts-dir", default="results/charts")
    parser.add_argument("--tables-md", default="results/processed/report_tables.md")
    args = parser.parse_args()

    agg_path = Path(args.agg_csv)
    rows = load_rows(agg_path)
    if not rows:
        print(f"No aggregated rows found at {agg_path}. Run live benchmarks and collect-results.sh first.")
        return 0

    tables_path = Path(args.tables_md)
    generate_markdown_tables(rows, tables_path)
    print(f"Generated Markdown tables -> {tables_path}")

    try:
        charts = generate_charts(rows, Path(args.charts_dir))
        for c in charts:
            print(f"Generated chart -> {c}")
    except ImportError as exc:
        print(f"WARNING: matplotlib/numpy not installed locally ({exc}); skipped PNG generation.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
