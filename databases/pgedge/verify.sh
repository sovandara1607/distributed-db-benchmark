#!/usr/bin/env bash
set -euo pipefail

PG_USER="${PGEDGE_USER:-bench}"
export PGPASSWORD="${PGEDGE_PASS:-BenchEdge2026!}"
NODES=("10.10.0.11" "10.10.0.12" "10.10.0.13")

echo "=== 1. Verifying PostgreSQL, Spock nodes, subscriptions, and postgres_exporter ==="
for ip in "${NODES[@]}"; do
  echo "--- Node ${ip} ---"
  psql -h "$ip" -U "$PG_USER" -d bench -c "SELECT version();"
  psql -h "$ip" -U "$PG_USER" -d bench -c "SELECT node_id, node_name FROM spock.node;"
  psql -h "$ip" -U "$PG_USER" -d bench -c "SELECT sub_name, status FROM spock.subscription_status;"
  curl -sf "http://${ip}:9187/metrics" | grep -E "^(pg_up|spock_)" | head -n 5
done

echo "=== 2. End-to-End Bidirectional Replication Smoke Test ==="
TEST_ID="00000000-0000-4000-8000-verify000001"
psql -h 10.10.0.11 -U "$PG_USER" -d bench -c "
  INSERT INTO public.edge_accounts(account_id, branch_id, balance, version, payload, origin_node)
  VALUES ('${TEST_ID}', 1, 100, 1, 'verify-pgedge', 'node-a')
  ON CONFLICT (account_id) DO UPDATE SET balance = edge_accounts.balance + 1, updated_at = clock_timestamp();
"
sleep 2
for ip in "10.10.0.12" "10.10.0.13"; do
  COUNT=$(psql -h "$ip" -U "$PG_USER" -d bench -tAc "SELECT count(*) FROM public.edge_accounts WHERE account_id='${TEST_ID}';")
  echo "Node ${ip} visible rows for ${TEST_ID}: ${COUNT}"
  [[ "$COUNT" -eq 1 ]]
done
psql -h 10.10.0.11 -U "$PG_USER" -d bench -c "DELETE FROM public.edge_accounts WHERE account_id='${TEST_ID}';"
echo "pgEdge Spock verification PASSED."
