"""Test 2: Replication Performance (Insert on Node A -> Poll visibility on Nodes B & C)."""

from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from benchmarks.common.adapters import create_adapter
from benchmarks.common.config import NODE_IPS, make_payload
from benchmarks.common.metrics import (
    LatencyTracker,
    PrometheusClient,
    ResultRecord,
    _percentile,
    push_to_pushgateway,
    write_result_json,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Test 2 (Replication Propagation Latency & Throughput).")
    parser.add_argument("--technology", required=True, choices=["pgedge", "couchdb", "cassandra", "tidb", "mariadb-galera"])
    parser.add_argument("--count", type=int, default=500, help="Number of marker records to insert on node-a")
    parser.add_argument("--poll-timeout", type=float, default=30.0)
    parser.add_argument("--records", type=int, default=100000)
    parser.add_argument("--run-id", type=int, default=1)
    parser.add_argument("--profile", default="8gb", choices=["8gb", "4gb"])
    parser.add_argument("--network", default="lan-1gbps-0ms")
    parser.add_argument("--cassandra-cl", default="LOCAL_QUORUM")
    parser.add_argument("--out-dir", default="results/raw")
    args = parser.parse_args()

    node_a = create_adapter(args.technology, NODE_IPS["node-a"], cassandra_cl=args.cassandra_cl)
    node_b = create_adapter(args.technology, NODE_IPS["node-b"], cassandra_cl=args.cassandra_cl)
    node_c = create_adapter(args.technology, NODE_IPS["node-c"], cassandra_cl=args.cassandra_cl)
    node_a.connect()
    node_b.connect()
    node_c.connect()

    sw_ver, db_ver = node_a.server_versions()
    ds_mb = node_a.dataset_size_mb()

    tracker = LatencyTracker()
    delays_ms: List[float] = []
    repl_errors = 0
    payload = make_payload("t2_repl")
    run_tag = int(time.time())

    prom_start = time.time()
    t_suite_start = time.perf_counter()

    try:
        for i in range(args.count):
            marker_id = f"repl-{run_tag}-r{args.run_id}-{i:06d}"
            row = {
                "account_id": marker_id,
                "branch_id": 1,
                "balance": i,
                "version": 1,
                "payload": payload,
                "updated_at": datetime.now(timezone.utc),
                "origin_node": "node-a",
            }
            t_write0 = time.perf_counter()
            try:
                node_a.insert_account(row)
                t_commit = time.perf_counter()
                tracker.record_write((t_commit - t_write0) * 1000.0)
            except Exception as exc:
                tracker.record_error(node_a.classify_error(exc))
                repl_errors += 1
                continue

            # Poll Node B and Node C until both observe marker_id
            seen_b = False
            seen_c = False
            deadline = t_commit + args.poll_timeout
            while time.perf_counter() < deadline:
                if not seen_b and node_b.get_account(marker_id) is not None:
                    seen_b = True
                if not seen_c and node_c.get_account(marker_id) is not None:
                    seen_c = True
                if seen_b and seen_c:
                    delays_ms.append((time.perf_counter() - t_commit) * 1000.0)
                    break
                time.sleep(0.002)
            else:
                repl_errors += 1
                tracker.record_error("ReplicationTimeout")
    finally:
        node_a.close()
        node_b.close()
        node_c.close()

    total_sync_sec = round(time.perf_counter() - t_suite_start, 3)
    prom_end = time.time()
    summary = tracker.summarize(total_sync_sec)

    sorted_delays = sorted(delays_ms)
    avg_delay = round(sum(sorted_delays) / len(sorted_delays), 3) if sorted_delays else 0.0
    p95_delay = round(_percentile(sorted_delays, 95), 3)
    max_delay = round(sorted_delays[-1], 3) if sorted_delays else 0.0
    repl_tps = round(len(delays_ms) / max(total_sync_sec, 0.001), 2)

    out_dir = Path(args.out_dir)
    prom = PrometheusClient()
    snap_path = out_dir / f"{args.technology}_test2_replication_run{args.run_id}_prom.json"
    cpu_pct, mem_mb = prom.collect_node_resources(prom_start, prom_end, snapshot_path=snap_path)

    tech_norm = args.technology.replace("-", "_")
    record = ResultRecord(
        technology=tech_norm,
        software_version=sw_ver,
        db_engine_version=db_ver,
        server_configuration="4vcpu-8gb-ssd" if args.profile == "8gb" else "2vcpu-4gb-ssd",
        dataset_size_mb=ds_mb,
        num_records=args.records,
        concurrent_clients=1,
        test_duration_sec=total_sync_sec,
        network_conditions=args.network,
        cpu_usage_pct=cpu_pct,
        memory_usage_mb=mem_mb,
        read_tps=0.0,
        write_tps=repl_tps,
        avg_latency_ms=summary["avg_latency_ms"],
        p95_latency_ms=summary["p95_latency_ms"],
        p99_latency_ms=summary["p99_latency_ms"],
        replication_delay_ms=avg_delay,
        recovery_time_sec=None,
        error_count=repl_errors,
        data_consistency_result="CONSISTENT" if repl_errors == 0 else "REPLICATION_ERRORS",
        test_id="test2_replication",
        run_id=args.run_id,
        details={
            "marker_count": args.count,
            "synced_count": len(delays_ms),
            "p95_replication_delay_ms": p95_delay,
            "max_replication_delay_ms": max_delay,
            "replication_throughput_rps": repl_tps,
        },
    )
    out_file = write_result_json(record, out_dir)
    push_to_pushgateway(record)
    print(f"[{record.technology}] test2 run={args.run_id} avg_lag={avg_delay}ms p95_lag={p95_delay}ms -> {out_file}")


if __name__ == "__main__":
    main()
