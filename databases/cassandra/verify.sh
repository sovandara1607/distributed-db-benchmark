#!/usr/bin/env bash
set -euo pipefail

NODES=("10.10.0.11" "10.10.0.12" "10.10.0.13")

echo "=== 1. Verifying Cassandra Ring & JMX Exporter (:7070) ==="
ssh -o StrictHostKeyChecking=no "ubuntu@10.10.0.11" "nodetool status"
for ip in "${NODES[@]}"; do
  echo "--- Node ${ip} JMX metrics ---"
  curl -sf "http://${ip}:7070/metrics" | grep -E "^cassandra_(client_request|storage|jvm_heap)" | head -n 5
done

echo "=== 2. CQL Write-on-A / Read-on-C Smoke Test (LOCAL_QUORUM) ==="
TEST_ID="00000000-0000-4000-8000-verify000001"
ssh -o StrictHostKeyChecking=no "ubuntu@10.10.0.11" "cqlsh 10.10.0.11 -e \"CONSISTENCY LOCAL_QUORUM; INSERT INTO edge_bench.edge_accounts (account_id, branch_id, balance, version, payload, updated_at, origin_node) VALUES ('${TEST_ID}', 1, 100, 1, 'verify-cassandra', toTimestamp(now()), 'node-a');\""
OUT=$(ssh -o StrictHostKeyChecking=no "ubuntu@10.10.0.13" "cqlsh 10.10.0.13 -e \"CONSISTENCY LOCAL_QUORUM; SELECT origin_node FROM edge_bench.edge_accounts WHERE account_id='${TEST_ID}';\"")
echo "$OUT"
echo "$OUT" | grep -q "node-a"
ssh -o StrictHostKeyChecking=no "ubuntu@10.10.0.11" "cqlsh 10.10.0.11 -e \"DELETE FROM edge_bench.edge_accounts WHERE account_id='${TEST_ID}';\""
echo "Apache Cassandra verification PASSED."
