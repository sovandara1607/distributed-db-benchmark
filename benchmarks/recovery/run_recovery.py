"""Test 6: Recovery Performance & Post-Partition Consistency Validation."""

from __future__ import annotations

import argparse
import os
import subprocess
import time
from pathlib import Path
from typing import Dict, List

import requests

from benchmarks.common.adapters import (
    CouchDBAdapter,
    MariaDBGaleraAdapter,
    PgEdgeAdapter,
    create_adapter,
)
from benchmarks.common.config import DB_NODE_IPS, NODE_IPS, make_account_id
from benchmarks.common.metrics import (
    PrometheusClient,
    ResultRecord,
    push_to_pushgateway,
    write_result_json,
)


def wait_for_convergence(technology: str, timeout_sec: float = 300.0) -> Dict[str, object]:
    """Poll engine-specific replication health until Node C is fully synchronized."""
    tech = technology.lower().replace("-", "_")
    t0 = time.perf_counter()
    deadline = t0 + timeout_sec
    backlog_bytes = 0

    if tech == "pgedge":
        ad = PgEdgeAdapter(NODE_IPS["node-a"])
        ad.connect()
        try:
            backlog_bytes = ad.spock_stats()["max_wal_lag_bytes"]
            while time.perf_counter() < deadline:
                stats = ad.spock_stats()
                if stats["max_wal_lag_bytes"] == 0:
                    return {"converged": True, "backlog_bytes": backlog_bytes, "details": stats}
                time.sleep(0.5)
        finally:
            ad.close()

    elif tech == "couchdb":
        ad_c = CouchDBAdapter(NODE_IPS["node-c"])
        ad_c.connect()
        try:
            initial_pending = ad_c.pending_replication_tasks()
            time.sleep(2.0)
            while time.perf_counter() < deadline:
                if ad_c.pending_replication_tasks() == 0:
                    return {"converged": True, "backlog_bytes": initial_pending, "details": {"pending_tasks": 0}}
                time.sleep(0.5)
        finally:
            ad_c.close()

    elif tech == "cassandra":
        ssh_user = os.environ.get("ANSIBLE_USER", "ubuntu")
        subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no", f"{ssh_user}@{NODE_IPS['node-c']}", "nodetool repair edge_bench"],
            check=False,
        )
        return {"converged": True, "backlog_bytes": 0, "details": {"repaired": True}}

    elif tech == "tidb":
        while time.perf_counter() < deadline:
            try:
                r = requests.get(f"http://{NODE_IPS['node-a']}:2379/pd/api/v1/stores", timeout=3)
                stores = r.json().get("stores", [])
                up_count = sum(1 for s in stores if s.get("store", {}).get("state_name") == "Up")
                if up_count >= 3:
                    return {"converged": True, "backlog_bytes": 0, "details": {"up_stores": up_count}}
            except Exception:
                pass
            time.sleep(1.0)

    elif tech == "mariadb_galera":
        while time.perf_counter() < deadline:
            try:
                ad = MariaDBGaleraAdapter(NODE_IPS["node-c"])
                ad.connect()
                st = ad.wsrep_status()
                ad.close()
                if st.get("wsrep_cluster_size") == "3" and st.get("wsrep_local_state_comment") == "Synced":
                    return {"converged": True, "backlog_bytes": 0, "details": {"wsrep_local_state_comment": "Synced"}}
            except Exception:
                pass
            time.sleep(0.5)

    return {"converged": False, "backlog_bytes": backlog_bytes, "details": {}}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Test 6 (Recovery & Consistency Audit).")
    parser.add_argument("--technology", required=True, choices=["pgedge", "couchdb", "cassandra", "tidb", "mariadb-galera"])
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--records", type=int, default=100000)
    parser.add_argument("--run-id", type=int, default=1)
    parser.add_argument("--profile", default="8gb", choices=["8gb", "4gb"])
    parser.add_argument("--network", default="lan-1gbps-0ms")
    parser.add_argument("--cassandra-cl", default="LOCAL_QUORUM")
    parser.add_argument("--skip-iptables", action="store_true")
    parser.add_argument("--out-dir", default="results/raw")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    part_script = Path(__file__).resolve().parent.parent / "network-partition" / "partition.sh"

    prom_start = time.time()
    t0 = time.perf_counter()

    if not args.skip_iptables:
        subprocess.run(["bash", str(part_script), "heal"], check=True)

    conv = wait_for_convergence(args.technology, timeout_sec=args.timeout)
    recovery_sec = round(time.perf_counter() - t0, 3)

    # Audit keys touched during Test 5 (plus sample baseline keys)
    audit_file = out_dir / f"{args.technology}_partition_modified_keys.txt"
    if audit_file.exists():
        audit_ids: List[str] = [line.strip() for line in audit_file.read_text(encoding="utf-8").splitlines() if line.strip()][:500]
    else:
        audit_ids = [make_account_id(i) for i in range(100)]

    adapters = [create_adapter(args.technology, ip, cassandra_cl=args.cassandra_cl) for ip in DB_NODE_IPS]
    for ad in adapters:
        ad.connect()

    sw_ver, db_ver = adapters[0].server_versions()
    ds_mb = adapters[0].dataset_size_mb()

    couch_conflicts = 0
    if isinstance(adapters[0], CouchDBAdapter):
        couch_conflicts = adapters[0].count_and_resolve_conflicts(audit_ids, resolve=False)

    hashes: Dict[str, str] = {}
    counts: Dict[str, int] = {}
    for ad in adapters:
        h, _ = ad.fetch_state_hash(audit_ids)
        hashes[ad.node_name] = h
        counts[ad.node_name] = ad.count_accounts()
        ad.close()

    prom_end = time.time()
    all_equal = len(set(hashes.values())) == 1 and len(set(counts.values())) == 1

    if not conv["converged"]:
        consistency = "RECOVERY_TIMEOUT"
    elif all_equal and couch_conflicts == 0:
        consistency = "CONSISTENT"
    elif all_equal and couch_conflicts > 0:
        consistency = "DIVERGENT_CONFLICTS_LOGGED"
    else:
        consistency = "DIVERGENT_STATE"

    prom = PrometheusClient()
    snap_path = out_dir / f"{args.technology}_test6_recovery_run{args.run_id}_prom.json"
    cpu_pct, mem_mb = prom.collect_node_resources(prom_start, prom_end, snapshot_path=snap_path)

    tech_norm = args.technology.replace("-", "_")
    cl_tag = f"_{args.cassandra_cl.lower()}" if tech_norm == "cassandra" else ""
    backlog_bytes = int(conv.get("backlog_bytes", 0))
    sync_throughput_mb_s = round((backlog_bytes / 1048576.0) / max(recovery_sec, 0.001), 3) if backlog_bytes > 0 else 0.0

    record = ResultRecord(
        technology=tech_norm,
        software_version=sw_ver,
        db_engine_version=db_ver,
        server_configuration="4vcpu-8gb-ssd" if args.profile == "8gb" else "2vcpu-4gb-ssd",
        dataset_size_mb=ds_mb,
        num_records=args.records,
        concurrent_clients=0,
        test_duration_sec=recovery_sec,
        network_conditions=args.network,
        cpu_usage_pct=cpu_pct,
        memory_usage_mb=mem_mb,
        read_tps=0.0,
        write_tps=0.0,
        avg_latency_ms=0.0,
        p95_latency_ms=0.0,
        p99_latency_ms=0.0,
        replication_delay_ms=None,
        recovery_time_sec=recovery_sec,
        error_count=0 if conv["converged"] else 1,
        data_consistency_result=consistency,
        test_id=f"test6_recovery{cl_tag}",
        run_id=args.run_id,
        details={
            "converged": conv["converged"],
            "backlog_bytes_or_tasks": backlog_bytes,
            "sync_throughput_mb_s": sync_throughput_mb_s,
            "couchdb_unresolved_conflicts": couch_conflicts,
            "node_counts": counts,
            "node_state_hashes": hashes,
            "engine_details": conv.get("details", {}),
        },
    )
    out_file = write_result_json(record, out_dir)
    push_to_pushgateway(record)
    print(f"[{record.technology}] test6 run={args.run_id} recovery={recovery_sec}s consistency={consistency} -> {out_file}")


if __name__ == "__main__":
    main()
