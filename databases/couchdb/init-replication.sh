#!/usr/bin/env bash
set -euo pipefail

COUCH_USER="${COUCH_USER:-admin}"
COUCH_PASS="${COUCH_PASS:-BenchEdge2026!}"
SINGLE_NODE=false

if [[ "${1:-}" == "--single-node" ]]; then
  SINGLE_NODE=true
fi

NODES=("10.10.0.11" "10.10.0.12" "10.10.0.13")
NAMES=("node-a" "node-b" "node-c")

if [[ "$SINGLE_NODE" == true ]]; then
  NODES=("10.10.0.11")
  NAMES=("node-a")
fi

echo "=== Initializing edge_accounts database and branch_id index ==="
for ip in "${NODES[@]}"; do
  curl -sf -u "${COUCH_USER}:${COUCH_PASS}" -X PUT "http://${ip}:5984/_users" >/dev/null || true
  curl -sf -u "${COUCH_USER}:${COUCH_PASS}" -X PUT "http://${ip}:5984/_replicator" >/dev/null || true
  curl -sf -u "${COUCH_USER}:${COUCH_PASS}" -X PUT "http://${ip}:5984/edge_accounts" >/dev/null || true

  curl -sf -u "${COUCH_USER}:${COUCH_PASS}" -X POST "http://${ip}:5984/edge_accounts/_index" \
    -H "Content-Type: application/json" \
    -d '{"index":{"fields":["branch_id"]},"name":"idx_branch_id","type":"json"}' >/dev/null
  echo "Initialized edge_accounts on ${ip}"
done

if [[ "$SINGLE_NODE" == true ]]; then
  echo "Single-node mode: skipping _replicator mesh."
  exit 0
fi

echo "=== Creating 6 continuous bidirectional _replicator documents ==="
create_repl() {
  local src_ip="$1" src_name="$2" dst_ip="$3" dst_name="$4"
  local doc_id="rep_${src_name}_to_${dst_name}"
  curl -sf -u "${COUCH_USER}:${COUCH_PASS}" -X PUT "http://${src_ip}:5984/_replicator/${doc_id}" \
    -H "Content-Type: application/json" \
    -d "{
      \"source\": \"http://${COUCH_USER}:${COUCH_PASS}@${src_ip}:5984/edge_accounts\",
      \"target\": \"http://${COUCH_USER}:${COUCH_PASS}@${dst_ip}:5984/edge_accounts\",
      \"continuous\": true,
      \"create_target\": false
    }" >/dev/null || true
  echo "Configured replication ${doc_id} on ${src_ip}"
}

for i in 0 1 2; do
  for j in 0 1 2; do
    [[ "$i" -eq "$j" ]] && continue
    create_repl "${NODES[$i]}" "${NAMES[$i]}" "${NODES[$j]}" "${NAMES[$j]}"
  done
done
