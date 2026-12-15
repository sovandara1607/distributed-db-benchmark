#!/usr/bin/env bash
set -euo pipefail

TECH="${1:-}"
HOST="${2:-10.10.0.11}"
DURATION="${3:-60}"
CLIENTS="${4:-16}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
RAW_DIR="${ROOT_DIR}/results/raw"
mkdir -p "$RAW_DIR"
TS="$(date +%Y%m%d_%H%M%S)"
OUT_LOG="${RAW_DIR}/native_${TECH}_${TS}.log"

case "$TECH" in
  pgedge)
    export PGPASSWORD="${PGEDGE_PASS:-BenchEdge2026!}"
    PG_USER="${PGEDGE_USER:-bench}"
    echo "Running pgbench against ${HOST} (${CLIENTS} clients, ${DURATION}s)..." | tee "$OUT_LOG"
    pgbench -h "$HOST" -U "$PG_USER" -d bench -i -s 10 | tee -a "$OUT_LOG"
    pgbench -h "$HOST" -U "$PG_USER" -d bench -c "$CLIENTS" -j 4 -T "$DURATION" | tee -a "$OUT_LOG"
    ;;
  tidb|mariadb-galera)
    PORT=3306
    USER="${GALERA_USER:-bench}"
    PASS="${GALERA_PASS:-BenchEdge2026!}"
    if [[ "$TECH" == "tidb" ]]; then
      PORT=4000
      USER="${TIDB_USER:-bench}"
      PASS="${TIDB_PASS:-BenchEdge2026!}"
    fi
    echo "Running sysbench oltp_read_write against ${HOST}:${PORT}..." | tee "$OUT_LOG"
    sysbench oltp_read_write --db-driver=mysql --mysql-host="$HOST" --mysql-port="$PORT" \
      --mysql-user="$USER" --mysql-password="$PASS" --mysql-db=edge_bench \
      --tables=4 --table-size=25000 prepare | tee -a "$OUT_LOG" || true
    sysbench oltp_read_write --db-driver=mysql --mysql-host="$HOST" --mysql-port="$PORT" \
      --mysql-user="$USER" --mysql-password="$PASS" --mysql-db=edge_bench \
      --tables=4 --table-size=25000 --threads="$CLIENTS" --time="$DURATION" run | tee -a "$OUT_LOG"
    ;;
  cassandra)
    echo "Running cassandra-stress against ${HOST}..." | tee "$OUT_LOG"
    cassandra-stress write duration="${DURATION}s" -rate threads="$CLIENTS" -node "$HOST" | tee -a "$OUT_LOG"
    cassandra-stress read duration="${DURATION}s" -rate threads="$CLIENTS" -node "$HOST" | tee -a "$OUT_LOG"
    ;;
  couchdb)
    echo "Running CouchDB native HTTP point-read saturation benchmark via Python httpx..." | tee "$OUT_LOG"
    python3 "${SCRIPT_DIR}/run_baseline.py" --technology couchdb --hosts "$HOST" --workload mixed --clients "$CLIENTS" --duration "$DURATION" | tee -a "$OUT_LOG"
    ;;
  *)
    echo "Usage: $0 <pgedge|couchdb|cassandra|tidb|mariadb-galera> [host] [duration_sec] [clients]" >&2
    exit 1
    ;;
esac
