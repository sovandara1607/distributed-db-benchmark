#!/usr/bin/env bash
set -euo pipefail

TIUP_BIN="${HOME}/.tiup/bin/tiup"
BENCH_USER="${TIDB_USER:-bench}"
BENCH_PASS="${TIDB_PASS:-BenchEdge2026!}"
NODES=("10.10.0.11" "10.10.0.12" "10.10.0.13")

echo "=== 1. Verifying TiUP Cluster Status & Native Prometheus Endpoints ==="
if [[ -x "$TIUP_BIN" ]]; then
  "$TIUP_BIN" cluster display tidb-edge
fi

for ip in "${NODES[@]}"; do
  echo "--- Node ${ip} ---"
  mysql -h "$ip" -P 4000 -u "$BENCH_USER" -p"$BENCH_PASS" -e "SELECT tidb_version();"
  curl -sf "http://${ip}:10080/metrics" | grep -E "^tidb_server_connections" | head -n 3
  curl -sf "http://${ip}:2379/metrics" | grep -E "^pd_cluster_status" | head -n 3
  curl -sf "http://${ip}:20180/metrics" | grep -E "^tikv_raftstore_" | head -n 3
done

echo "=== 2. TiDB Cross-Node Strong Consistency Smoke Test ==="
TEST_ID="00000000-0000-4000-8000-verify000001"
mysql -h 10.10.0.11 -P 4000 -u "$BENCH_USER" -p"$BENCH_PASS" edge_bench -e \
  "INSERT INTO edge_accounts(account_id, branch_id, balance, version, payload, origin_node) VALUES ('${TEST_ID}', 1, 100, 1, 'verify-tidb', 'node-a') ON DUPLICATE KEY UPDATE balance=balance+1;"
GOT=$(mysql -h 10.10.0.13 -P 4000 -u "$BENCH_USER" -p"$BENCH_PASS" edge_bench -Nse \
  "SELECT origin_node FROM edge_accounts WHERE account_id='${TEST_ID}';")
echo "Node-C visible origin_node: ${GOT}"
[[ "$GOT" == "node-a" ]]
mysql -h 10.10.0.11 -P 4000 -u "$BENCH_USER" -p"$BENCH_PASS" edge_bench -e \
  "DELETE FROM edge_accounts WHERE account_id='${TEST_ID}';"
echo "TiDB v8.5 LTS verification PASSED."
