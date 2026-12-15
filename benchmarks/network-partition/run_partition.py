"""Test 5: Network Partition & Offline Operation (Node C isolated from Nodes A & B)."""

from __future__ import annotations

import argparse
import random
import subprocess
import threading
import time
from pathlib import Path
from typing import List

from benchmarks.common.adapters import create_adapter
from benchmarks.common.config import NODE_IPS, host_to_node_name, make_account_id, make_payload
from benchmarks.common.metrics import (
    LatencyTracker,
    PrometheusClient,
    ResultRecord,
    push_to_pushgateway,
    write_result_json,
)


def partition_worker(
    technology: str,
    host: str,
    cassandra_cl: str,
    records: int,
    end_time: float,
    tracker: LatencyTracker,
    written_ids: List[str],
    id_lock: threading.Lock,
    worker_id: int,
) -> None:
    adapter = create_adapter(technology, host, cassandra_cl=cassandra_cl)
    try:
        adapter.connect()
    except Exception as exc:
        tracker.record_error(adapter.classify_error(exc))
        return

    rng = random.Random(8000 + worker_id)
    node_name = host_to_node_name(host)
    payload = make_payload(f"t5_{node_name}")
    ver = 200
    try:
        while time.monotonic() < end_time:
            idx = rng.randrange(0, records)
            aid = make_account_id(idx)
            is_read = rng.random() < 0.50
            t0 = time.perf_counter()
            try:
                if is_read:
                    adapter.get_account(aid)
                    tracker.record_read((time.perf_counter() - t0) * 1000.0)
                else:
                    ver += 1
                    adapter.update_account(aid, 5, ver, node_name, payload)
                    tracker.record_write((time.perf_counter() - t0) * 1000.0)
                    with id_lock:
                        if len(written_ids) < 2000:
                            written_ids.append(aid)
            except Exception as exc:
                tracker.record_error(adapter.classify_error(exc))
    finally:
        adapter.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Test 5 (Network Partition & Offline Behavior).")
    parser.add_argument("--technology", required=True, choices=["pgedge", "couchdb", "cassandra", "tidb", "mariadb-galera"])
    parser.add_argument("--duration", type=int, default=120)
    parser.add_argument("--clients-per-node", type=int, default=4)
    parser.add_argument("--records", type=int, default=100000)
    parser.add_argument("--run-id", type=int, default=1)
    parser.add_argument("--profile", default="8gb", choices=["8gb", "4gb"])
    parser.add_argument("--network", default="lan-1gbps-0ms")
    parser.add_argument("--cassandra-cl", default="LOCAL_QUORUM")
    parser.add_argument("--leave-partitioned", action="store_true", help="Keep partition active for immediate Test 6 recovery")
    parser.add_argument("--skip-iptables", action="store_true", help="Skip SSH iptables call (dry/local simulation)")
    parser.add_argument("--out-dir", default="results/raw")
    args = parser.parse_args()

    part_script = Path(__file__).resolve().parent / "partition.sh"
    meta = create_adapter(args.technology, NODE_IPS["node-a"], cassandra_cl=args.cassandra_cl)
    meta.connect()
    sw_ver, db_ver = meta.server_versions()
    ds_mb = meta.dataset_size_mb()
    meta.close()

    if not args.skip_iptables:
        subprocess.run(["bash", str(part_script), "isolate"], check=True)
        time.sleep(5.0)  # allow cluster failure detectors / wsrep / Raft to register partition

    maj_tracker = LatencyTracker()
    iso_tracker = LatencyTracker()
    written_ids: List[str] = []
    id_lock = threading.Lock()

    prom_start = time.time()
    end_time = time.monotonic() + args.duration

    threads = []
    wid = 0
    for host in (NODE_IPS["node-a"], NODE_IPS["node-b"]):
        for _ in range(args.clients_per_node):
            t = threading.Thread(
                target=partition_worker,
                args=(args.technology, host, args.cassandra_cl, args.records, end_time, maj_tracker, written_ids, id_lock, wid),
                daemon=True,
            )
            t.start()
            threads.append(t)
            wid += 1

    for _ in range(args.clients_per_node):
        t = threading.Thread(
            target=partition_worker,
            args=(args.technology, NODE_IPS["node-c"], args.cassandra_cl, args.records, end_time, iso_tracker, written_ids, id_lock, wid),
            daemon=True,
        )
        t.start()
        threads.append(t)
        wid += 1

    for t in threads:
        t.join()
    prom_end = time.time()

    if not args.leave_partitioned and not args.skip_iptables:
        subprocess.run(["bash", str(part_script), "heal"], check=True)

    maj_sum = maj_tracker.summarize(float(args.duration))
    iso_sum = iso_tracker.summarize(float(args.duration))
    agg = LatencyTracker()
    agg.merge(maj_tracker)
    agg.merge(iso_tracker)
    agg_sum = agg.summarize(float(args.duration))

    out_dir = Path(args.out_dir)
    # Persist modified account IDs so Test 6 recovery can audit those exact keys
    audit_file = out_dir / f"{args.technology}_partition_modified_keys.txt"
    audit_file.parent.mkdir(parents=True, exist_ok=True)
    audit_file.write_text("\n".join(sorted(set(written_ids))), encoding="utf-8")

    prom = PrometheusClient()
    snap_path = out_dir / f"{args.technology}_test5_partition_run{args.run_id}_prom.json"
    cpu_pct, mem_mb = prom.collect_node_resources(prom_start, prom_end, snapshot_path=snap_path)

    isolated_writes_accepted = iso_sum["write_count"] > 0
    isolated_reads_accepted = iso_sum["read_count"] > 0
    consistency = "AP_OFFLINE_WRITES_ACCEPTED" if isolated_writes_accepted else "REJECTED_QUORUM"

    tech_norm = args.technology.replace("-", "_")
    cl_tag = f"_{args.cassandra_cl.lower()}" if tech_norm == "cassandra" else ""
    record = ResultRecord(
        technology=tech_norm,
        software_version=sw_ver,
        db_engine_version=db_ver,
        server_configuration="4vcpu-8gb-ssd" if args.profile == "8gb" else "2vcpu-4gb-ssd",
        dataset_size_mb=ds_mb,
        num_records=args.records,
        concurrent_clients=args.clients_per_node * 3,
        test_duration_sec=float(args.duration),
        network_conditions=f"{args.network}+partition-node-c",
        cpu_usage_pct=cpu_pct,
        memory_usage_mb=mem_mb,
        read_tps=agg_sum["read_tps"],
        write_tps=agg_sum["write_tps"],
        avg_latency_ms=agg_sum["avg_latency_ms"],
        p95_latency_ms=agg_sum["p95_latency_ms"],
        p99_latency_ms=agg_sum["p99_latency_ms"],
        replication_delay_ms=None,
        recovery_time_sec=None,
        error_count=agg_sum["error_count"],
        data_consistency_result=consistency,
        test_id=f"test5_partition{cl_tag}",
        run_id=args.run_id,
        details={
            "cassandra_cl": args.cassandra_cl if tech_norm == "cassandra" else None,
            "isolated_writes_accepted": isolated_writes_accepted,
            "isolated_reads_accepted": isolated_reads_accepted,
            "majority_partition": maj_sum,
            "isolated_node_c": iso_sum,
            "modified_keys_file": str(audit_file),
        },
    )
    out_file = write_result_json(record, out_dir)
    push_to_pushgateway(record)
    print(f"[{record.technology}] test5 run={args.run_id} iso_writes={iso_sum['write_count']} iso_errs={iso_sum['error_count']} -> {out_file}")


if __name__ == "__main__":
    main()
