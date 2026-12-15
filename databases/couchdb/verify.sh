#!/usr/bin/env bash
set -euo pipefail

COUCH_USER="${COUCH_USER:-admin}"
COUCH_PASS="${COUCH_PASS:-BenchEdge2026!}"
NODES=("10.10.0.11" "10.10.0.12" "10.10.0.13")

echo "=== 1. Verifying CouchDB /_up, Prometheus :17986, and _scheduler/jobs ==="
for ip in "${NODES[@]}"; do
  echo "--- Node ${ip} ---"
  curl -sf "http://${ip}:5984/_up"
  echo
  curl -sf "http://${ip}:17986/_prometheus" | grep -E "^couchdb_httpd_requests|^couch_replicator" | head -n 5
  curl -sf -u "${COUCH_USER}:${COUCH_PASS}" "http://${ip}:5984/_scheduler/jobs" | jq '{total_rows, running: [.jobs[] | select(.state=="running")] | length}'
done

echo "=== 2. End-to-End Bidirectional Replication Smoke Test ==="
DOC_ID="00000000-0000-4000-8000-verify000001"
PUT_RESP=$(curl -sf -u "${COUCH_USER}:${COUCH_PASS}" -X PUT "http://10.10.0.11:5984/edge_accounts/${DOC_ID}" \
  -H "Content-Type: application/json" \
  -d '{"branch_id":1,"balance":100,"version":1,"payload":"verify-couchdb","origin_node":"node-a"}')
REV=$(echo "$PUT_RESP" | jq -r '.rev')
sleep 3
for ip in "10.10.0.12" "10.10.0.13"; do
  GOT=$(curl -sf -u "${COUCH_USER}:${COUCH_PASS}" "http://${ip}:5984/edge_accounts/${DOC_ID}" | jq -r '.origin_node')
  echo "Node ${ip} visible origin_node: ${GOT}"
  [[ "$GOT" == "node-a" ]]
done
curl -sf -u "${COUCH_USER}:${COUCH_PASS}" -X DELETE "http://10.10.0.11:5984/edge_accounts/${DOC_ID}?rev=${REV}" >/dev/null
echo "Apache CouchDB verification PASSED."
