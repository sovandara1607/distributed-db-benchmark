#!/usr/bin/env bash
set -euo pipefail

BENCH_USER="${GALERA_USER:-bench}"
BENCH_PASS="${GALERA_PASS:-BenchEdge2026!}"
NODES=("10.10.0.11" "10.10.0.12" "10.10.0.13")

echo "=== 1. Verifying MariaDB Galera wsrep status & mysqld_exporter (:9104) ==="
for ip in "${NODES[@]}"; do
  echo "--- Node ${ip} ---"
  mariadb -h "$ip" -u "$BENCH_USER" -p"$BENCH_PASS" -e \
    "SHOW STATUS WHERE Variable_name IN ('wsrep_cluster_size','wsrep_cluster_status','wsrep_local_state_comment','wsrep_ready');"
  curl -sf "http://${ip}:9104/metrics" | grep -E "^mysql_global_status_wsrep_(cluster_size|cluster_status|ready)" | head -n 5
done

echo "=== 2. Multi-Primary Synchronous Write-on-B / Read-on-C Smoke Test ==="
TEST_ID="00000000-0000-4000-8000-verify000001"
mariadb -h 10.10.0.12 -u "$BENCH_USER" -p"$BENCH_PASS" edge_bench -e \
  "INSERT INTO edge_accounts(account_id, branch_id, balance, version, payload, origin_node) VALUES ('${TEST_ID}', 2, 100, 1, 'verify-galera', 'node-b') ON DUPLICATE KEY UPDATE balance=balance+1;"
GOT=$(mariadb -h 10.10.0.13 -u "$BENCH_USER" -p"$BENCH_PASS" edge_bench -Nse \
  "SELECT origin_node FROM edge_accounts WHERE account_id='${TEST_ID}';")
echo "Node-C visible origin_node: ${GOT}"
[[ "$GOT" == "node-b" ]]
mariadb -h 10.10.0.11 -u "$BENCH_USER" -p"$BENCH_PASS" edge_bench -e \
  "DELETE FROM edge_accounts WHERE account_id='${TEST_ID}';"
echo "MariaDB Galera verification PASSED."
