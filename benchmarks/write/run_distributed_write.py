"""Test 3: Distributed Write Performance across Nodes A, B, and C (non-overlapping keys)."""

from __future__ import annotations

import argparse
import random
import threading
import time
from pathlib import Path
from typing import Dict

from benchmarks.common.adapters import create_adapter
from benchmarks.common.config import DB_NODE_IPS, host_to_node_name, make_account_id, make_payload
from benchmarks.common.metrics import (
    LatencyTracker,
    PrometheusClient,
    ResultRecord,
    push_to_pushgateway,
    write_result_json,
)


def node_write_worker(
    technology: str,
    host: str,
    branch_id: int,
    cassandra_cl: str,
    records: int,
    warmup_end: float,
    measure_end: float,
    node_tracker: LatencyTracker,
    worker_id: int,
) -> None:
    adapter = create_adapter(technology, host, cassandra_cl=cassandra_cl)
    adapter.connect()
    rng = random.Random(5000 + worker_id)
    node_name = host_to_node_name(host)
    payload = make_payload(f"t3_{node_name}")
    ver = 2
    try:
        while time.monotonic() < measure_end:
            in_measure = time.monotonic() >= warmup_end
            # Non-overlapping key range per node: index % 3 == (branch_id - 1)
            slot = rng.randrange(0, max(1, records // 3))
            idx = slot * 3 + (branch_id - 1)
            if idx >= records:
                idx = branch_id - 1
            aid = make_account_id(idx)
            ver += 1
            t0 = time.perf_counter()
            try:
                adapter.update_account(aid, 1, ver, node_name, payload)
                if in_measure:
                    node_tracker.record_write((time.perf_counter() - t0) * 1000.0)
            except Exception as exc:
                if in_measure:
                    node_tracker.record_error(adapter.classify_error(exc))
    finally:
        adapter.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Test 3 (Distributed Non-Overlapping Writes).")
    parser.add_argument("--technology", required=True, choices=["pgedge", "couchdb", "cassandra", "tidb", "mariadb-galera"])
    parser.add_argument("--clients-per-node", type=int, default=8)
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--warmup", type=int, default=15)
    parser.add_argument("--records", type=int, default=100000)
    parser.add_argument("--run-id", type=int, default=1)
    parser.add_argument("--profile", default="8gb", choices=["8gb", "4gb"])
    parser.add_argument("--network", default="lan-1gbps-0ms")
    parser.add_argument("--cassandra-cl", default="LOCAL_QUORUM")
    parser.add_argument("--out-dir", default="results/raw")
    args = parser.parse_args()

    meta = create_adapter(args.technology, DB_NODE_IPS[0], cassandra_cl=args.cassandra_cl)
    meta.connect()
    sw_ver, db_ver = meta.server_versions()
    ds_mb = meta.dataset_size_mb()
    meta.close()

    per_node_trackers: Dict[str, LatencyTracker] = {h: LatencyTracker() for h in DB_NODE_IPS}
    warmup_end = time.monotonic() + args.warmup
    measure_end = warmup_end + args.duration
    prom_start = time.time() + args.warmup

    threads = []
    wid = 0
    for branch_id, host in enumerate(DB_NODE_IPS, start=1):
        for _ in range(args.clients_per_node):
            t = threading.Thread(
                target=node_write_worker,
                args=(args.technology, host, branch_id, args.cassandra_cl, args.records, warmup_end, measure_end, per_node_trackers[host], wid),
                daemon=True,
            )
            t.start()
            threads.append(t)
            wid += 1

    for t in threads:
        t.join()
    prom_end = time.time()

    agg = LatencyTracker()
    per_node_summary = {}
    for host, tr in per_node_trackers.items():
        agg.merge(tr)
        per_node_summary[host_to_node_name(host)] = tr.summarize(float(args.duration))

    summary = agg.summarize(float(args.duration))
    total_attempts = summary["write_count"] + summary["error_count"]
    write_avail_pct = round((summary["write_count"] / total_attempts) * 100.0, 3) if total_attempts else 0.0

    out_dir = Path(args.out_dir)
    prom = PrometheusClient()
    snap_path = out_dir / f"{args.technology}_test3_distributed_write_run{args.run_id}_prom.json"
    cpu_pct, mem_mb = prom.collect_node_resources(prom_start, prom_end, snapshot_path=snap_path)

    tech_norm = args.technology.replace("-", "_")
    record = ResultRecord(
        technology=tech_norm,
        software_version=sw_ver,
        db_engine_version=db_ver,
        server_configuration="4vcpu-8gb-ssd" if args.profile == "8gb" else "2vcpu-4gb-ssd",
        dataset_size_mb=ds_mb,
        num_records=args.records,
        concurrent_clients=args.clients_per_node * len(DB_NODE_IPS),
        test_duration_sec=float(args.duration),
        network_conditions=args.network,
        cpu_usage_pct=cpu_pct,
        memory_usage_mb=mem_mb,
        read_tps=0.0,
        write_tps=summary["write_tps"],
        avg_latency_ms=summary["avg_latency_ms"],
        p95_latency_ms=summary["p95_latency_ms"],
        p99_latency_ms=summary["p99_latency_ms"],
        replication_delay_ms=None,
        recovery_time_sec=None,
        error_count=summary["error_count"],
        data_consistency_result="CONSISTENT" if summary["error_count"] == 0 else "ERRORS_OBSERVED",
        test_id="test3_distributed_write",
        run_id=args.run_id,
        details={
            "write_availability_pct": write_avail_pct,
            "per_node": per_node_summary,
            "error_breakdown": summary["error_breakdown"],
        },
    )
    out_file = write_result_json(record, out_dir)
    push_to_pushgateway(record)
    print(f"[{record.technology}] test3 run={args.run_id} agg_write_tps={record.write_tps} avail={write_avail_pct}% -> {out_file}")


if __name__ == "__main__":
    main()
