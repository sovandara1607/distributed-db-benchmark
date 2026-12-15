"""Test 4: Concurrent Conflict Resolution on 100 shared hot keys across Nodes A, B, and C."""

from __future__ import annotations

import argparse
import threading
import time
from pathlib import Path
from typing import Dict, List

from benchmarks.common.adapters import (
    CouchDBAdapter,
    MariaDBGaleraAdapter,
    PgEdgeAdapter,
    create_adapter,
)
from benchmarks.common.config import DB_NODE_IPS, host_to_node_name, make_account_id, make_payload
from benchmarks.common.metrics import (
    LatencyTracker,
    PrometheusClient,
    ResultRecord,
    push_to_pushgateway,
    write_result_json,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Test 4 (Multi-Node Conflict Resolution).")
    parser.add_argument("--technology", required=True, choices=["pgedge", "couchdb", "cassandra", "tidb", "mariadb-galera"])
    parser.add_argument("--hot-keys", type=int, default=100)
    parser.add_argument("--rounds", type=int, default=5, help="Concurrent colliding update rounds per hot key")
    parser.add_argument("--records", type=int, default=100000)
    parser.add_argument("--run-id", type=int, default=1)
    parser.add_argument("--profile", default="8gb", choices=["8gb", "4gb"])
    parser.add_argument("--network", default="lan-1gbps-0ms")
    parser.add_argument("--cassandra-cl", default="LOCAL_QUORUM")
    parser.add_argument("--delta-apply", action="store_true", help="Also exercise pgEdge Spock delta_apply on edge_counters")
    parser.add_argument("--out-dir", default="results/raw")
    args = parser.parse_args()

    adapters = [create_adapter(args.technology, ip, cassandra_cl=args.cassandra_cl) for ip in DB_NODE_IPS]
    for a in adapters:
        a.connect()

    sw_ver, db_ver = adapters[0].server_versions()
    ds_mb = adapters[0].dataset_size_mb()

    spock_before = adapters[0].spock_stats()["conflicts"] if isinstance(adapters[0], PgEdgeAdapter) else 0
    galera_before = int(adapters[0].wsrep_status().get("wsrep_local_cert_failures", 0)) if isinstance(adapters[0], MariaDBGaleraAdapter) else 0

    tracker = LatencyTracker()
    hot_ids: List[str] = [make_account_id(i) for i in range(args.hot_keys)]

    prom_start = time.time()
    t_start = time.perf_counter()

    def fire_round(adapter, key_id: str, ver: int, barrier: threading.Barrier) -> None:
        node_name = host_to_node_name(adapter.host)
        payload = make_payload(f"t4_{node_name}_v{ver}")
        barrier.wait(timeout=10.0)
        t0 = time.perf_counter()
        try:
            if args.delta_apply and isinstance(adapter, PgEdgeAdapter):
                adapter.update_delta_counter(key_id, 10)
            else:
                adapter.update_account(key_id, 10, ver, node_name, payload)
            tracker.record_write((time.perf_counter() - t0) * 1000.0)
        except Exception as exc:
            tracker.record_error(adapter.classify_error(exc))

    for r in range(args.rounds):
        ver = 100 + r
        for kid in hot_ids:
            barrier = threading.Barrier(len(adapters))
            threads = [
                threading.Thread(target=fire_round, args=(ad, kid, ver, barrier), daemon=True)
                for ad in adapters
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

    # Convergence window + engine-specific conflict audit/cleanup
    t_resolve0 = time.perf_counter()
    time.sleep(5.0)

    couch_conflicts_resolved = 0
    if isinstance(adapters[0], CouchDBAdapter):
        couch_conflicts_resolved = adapters[0].count_and_resolve_conflicts(hot_ids, resolve=True)
        time.sleep(3.0)

    resolution_sec = round(time.perf_counter() - t_resolve0, 3)
    duration_sec = round(time.perf_counter() - t_start, 3)
    prom_end = time.time()

    hashes: Dict[str, str] = {}
    for ad in adapters:
        h, _ = ad.fetch_state_hash(hot_ids)
        hashes[ad.node_name] = h

    all_equal = len(set(hashes.values())) == 1
    spock_after = adapters[0].spock_stats()["conflicts"] if isinstance(adapters[0], PgEdgeAdapter) else 0
    galera_after = int(adapters[0].wsrep_status().get("wsrep_local_cert_failures", 0)) if isinstance(adapters[0], MariaDBGaleraAdapter) else 0

    for ad in adapters:
        ad.close()

    summary = tracker.summarize(duration_sec)
    out_dir = Path(args.out_dir)
    prom = PrometheusClient()
    snap_path = out_dir / f"{args.technology}_test4_conflict_run{args.run_id}_prom.json"
    cpu_pct, mem_mb = prom.collect_node_resources(prom_start, prom_end, snapshot_path=snap_path)

    tech_norm = args.technology.replace("-", "_")
    if tech_norm == "pgedge":
        mechanism = "spock_delta_apply" if args.delta_apply else "spock_last_update_wins"
        conflicts_observed = max(0, spock_after - spock_before)
    elif tech_norm == "couchdb":
        mechanism = "revision_tree_conflicts_plus_app_lww_cleanup"
        conflicts_observed = couch_conflicts_resolved
    elif tech_norm == "cassandra":
        mechanism = "cell_level_microsecond_lww"
        conflicts_observed = args.hot_keys * args.rounds * 2
    elif tech_norm == "tidb":
        mechanism = "distributed_2pc_lock_or_write_conflict_abort"
        conflicts_observed = summary["error_count"]
    else:
        mechanism = "wsrep_optimistic_certification_rollback"
        conflicts_observed = max(summary["error_count"], galera_after - galera_before)

    consistency = "CONSISTENT" if all_equal else "DIVERGENT_STATE"
    record = ResultRecord(
        technology=tech_norm,
        software_version=sw_ver,
        db_engine_version=db_ver,
        server_configuration="4vcpu-8gb-ssd" if args.profile == "8gb" else "2vcpu-4gb-ssd",
        dataset_size_mb=ds_mb,
        num_records=args.records,
        concurrent_clients=len(DB_NODE_IPS),
        test_duration_sec=duration_sec,
        network_conditions=args.network,
        cpu_usage_pct=cpu_pct,
        memory_usage_mb=mem_mb,
        read_tps=summary["read_tps"],
        write_tps=summary["write_tps"],
        avg_latency_ms=summary["avg_latency_ms"],
        p95_latency_ms=summary["p95_latency_ms"],
        p99_latency_ms=summary["p99_latency_ms"],
        replication_delay_ms=None,
        recovery_time_sec=resolution_sec,
        error_count=summary["error_count"],
        data_consistency_result=consistency,
        test_id="test4_conflict_delta" if args.delta_apply else "test4_conflict",
        run_id=args.run_id,
        details={
            "resolution_mechanism": mechanism,
            "conflicts_detected": conflicts_observed,
            "resolution_time_sec": resolution_sec,
            "node_state_hashes": hashes,
            "error_breakdown": summary["error_breakdown"],
        },
    )
    out_file = write_result_json(record, out_dir)
    push_to_pushgateway(record)
    print(f"[{record.technology}] test4 run={args.run_id} conflicts={conflicts_observed} consistency={consistency} -> {out_file}")


if __name__ == "__main__":
    main()
