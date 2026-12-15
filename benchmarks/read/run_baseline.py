"""Test 1 (Single-Node Baseline) & Test 7 (1/2/3-Node Scalability) runner."""

from __future__ import annotations

import argparse
import random
import threading
import time
from pathlib import Path

from benchmarks.common.adapters import create_adapter
from benchmarks.common.config import host_to_node_name, make_account_id, make_payload
from benchmarks.common.metrics import (
    LatencyTracker,
    PrometheusClient,
    ResultRecord,
    push_to_pushgateway,
    write_result_json,
)


def worker_loop(
    technology: str,
    host: str,
    cassandra_cl: str,
    workload: str,
    records: int,
    warmup_end: float,
    measure_end: float,
    tracker: LatencyTracker,
    worker_id: int,
) -> None:
    adapter = create_adapter(technology, host, cassandra_cl=cassandra_cl)
    adapter.connect()
    rng = random.Random(1000 + worker_id)
    node_name = host_to_node_name(host)
    payload = make_payload(f"t1_{node_name}")
    ver = 2
    try:
        while time.monotonic() < measure_end:
            now = time.monotonic()
            in_measure = now >= warmup_end
            idx = rng.randrange(0, records)
            aid = make_account_id(idx)
            is_read = workload == "read" or (workload == "mixed" and rng.random() < 0.70)

            t0 = time.perf_counter()
            try:
                if is_read:
                    adapter.get_account(aid)
                    if in_measure:
                        tracker.record_read((time.perf_counter() - t0) * 1000.0)
                else:
                    ver += 1
                    adapter.update_account(aid, 1, ver, node_name, payload)
                    if in_measure:
                        tracker.record_write((time.perf_counter() - t0) * 1000.0)
            except Exception as exc:
                if in_measure:
                    tracker.record_error(adapter.classify_error(exc))
    finally:
        adapter.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Test 1 (Baseline) or Test 7 (Scalability).")
    parser.add_argument("--technology", required=True, choices=["pgedge", "couchdb", "cassandra", "tidb", "mariadb-galera"])
    parser.add_argument("--hosts", default="10.10.0.11", help="Comma-separated target DB node IPs")
    parser.add_argument("--test-id", default="test1_baseline", choices=["test1_baseline", "test7_scale_1n", "test7_scale_2n", "test7_scale_3n"])
    parser.add_argument("--workload", default="mixed", choices=["read", "write", "mixed"])
    parser.add_argument("--clients", type=int, default=16)
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--warmup", type=int, default=15)
    parser.add_argument("--records", type=int, default=100000)
    parser.add_argument("--run-id", type=int, default=1)
    parser.add_argument("--profile", default="8gb", choices=["8gb", "4gb"])
    parser.add_argument("--network", default="lan-1gbps-0ms")
    parser.add_argument("--cassandra-cl", default="LOCAL_QUORUM")
    parser.add_argument("--out-dir", default="results/raw")
    args = parser.parse_args()

    hosts = [h.strip() for h in args.hosts.split(",") if h.strip()]
    meta_adapter = create_adapter(args.technology, hosts[0], cassandra_cl=args.cassandra_cl)
    meta_adapter.connect()
    sw_ver, db_ver = meta_adapter.server_versions()
    ds_mb = meta_adapter.dataset_size_mb()
    meta_adapter.close()

    tracker = LatencyTracker()
    now_mono = time.monotonic()
    warmup_end = now_mono + args.warmup
    measure_end = warmup_end + args.duration

    prom_start = time.time() + args.warmup
    threads = []
    for i in range(args.clients):
        target_host = hosts[i % len(hosts)]
        t = threading.Thread(
            target=worker_loop,
            args=(args.technology, target_host, args.cassandra_cl, args.workload, args.records, warmup_end, measure_end, tracker, i),
            daemon=True,
        )
        t.start()
        threads.append(t)

    for t in threads:
        t.join()
    prom_end = time.time()

    summary = tracker.summarize(float(args.duration))
    out_dir = Path(args.out_dir)
    prom = PrometheusClient()
    snap_path = out_dir / f"{args.technology}_{args.test_id}_{args.workload}_run{args.run_id}_prom.json"
    cpu_pct, mem_mb = prom.collect_node_resources(prom_start, prom_end, snapshot_path=snap_path)

    server_cfg = "4vcpu-8gb-ssd" if args.profile == "8gb" else "2vcpu-4gb-ssd"
    tech_norm = args.technology.replace("-", "_")
    record = ResultRecord(
        technology=tech_norm,
        software_version=sw_ver,
        db_engine_version=db_ver,
        server_configuration=server_cfg,
        dataset_size_mb=ds_mb,
        num_records=args.records,
        concurrent_clients=args.clients,
        test_duration_sec=float(args.duration),
        network_conditions=args.network,
        cpu_usage_pct=cpu_pct,
        memory_usage_mb=mem_mb,
        read_tps=summary["read_tps"],
        write_tps=summary["write_tps"],
        avg_latency_ms=summary["avg_latency_ms"],
        p95_latency_ms=summary["p95_latency_ms"],
        p99_latency_ms=summary["p99_latency_ms"],
        replication_delay_ms=None,
        recovery_time_sec=None,
        error_count=summary["error_count"],
        data_consistency_result="CONSISTENT" if summary["error_count"] == 0 else "ERRORS_OBSERVED",
        test_id=f"{args.test_id}_{args.workload}",
        run_id=args.run_id,
        details={
            "hosts": hosts,
            "workload": args.workload,
            "cassandra_cl": args.cassandra_cl if tech_norm == "cassandra" else None,
            "error_breakdown": summary["error_breakdown"],
        },
    )
    out_file = write_result_json(record, out_dir)
    push_to_pushgateway(record)
    print(f"[{record.technology}] {record.test_id} run={args.run_id} read_tps={record.read_tps} write_tps={record.write_tps} p95={record.p95_latency_ms}ms -> {out_file}")


if __name__ == "__main__":
    main()
