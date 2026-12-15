#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
export PYTHONPATH="${ROOT_DIR}"

TECH="${1:-}"
shift || true

TESTS="1,2,3,4,5,6,7"
RUNS=3
PROFILE="4gb"
NETWORK="lan-1gbps-0ms"
RECORDS=100000
SKIP_CLOCK_CHECK=false

usage() {
  cat <<EOF
Usage: $0 <pgedge|couchdb|cassandra|tidb|mariadb-galera> [options]

Options:
  --tests 1,2,3,4,5,6,7              Comma-separated tests to run (default: all)
  --runs 3                           Repetitions per test (default: 3)
  --profile 8gb|4gb                  Hardware profile metadata (default: 4gb)
  --network lan-1gbps-0ms|wan-...    Network condition label (default: lan-1gbps-0ms)
  --records 100000                   Seeded record count (default: 100000)
  --skip-clock-check                 Skip pre-flight chrony <2ms check
EOF
  exit 1
}

case "$TECH" in
  pgedge|couchdb|cassandra|tidb|mariadb-galera) ;;
  *) usage ;;
esac

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tests) TESTS="${2:-}"; shift 2 ;;
    --runs) RUNS="${2:-3}"; shift 2 ;;
    --profile) PROFILE="${2:-4gb}"; shift 2 ;;
    --network) NETWORK="${2:-lan-1gbps-0ms}"; shift 2 ;;
    --records) RECORDS="${2:-100000}"; shift 2 ;;
    --skip-clock-check) SKIP_CLOCK_CHECK=true; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown option: $1" >&2; usage ;;
  esac
done

run_sliced() {
  if command -v systemd-run >/dev/null 2>&1 && systemctl is-system-running >/dev/null 2>&1; then
    systemd-run --quiet --scope --slice=benchmark.slice "$@"
  else
    "$@"
  fi
}

if [[ "$SKIP_CLOCK_CHECK" == false ]]; then
  echo "=== Pre-Flight: Checking chrony clock skew (< 2.0 ms) ==="
  ansible-playbook -i "${ROOT_DIR}/infrastructure/ansible/inventory.ini" \
    "${ROOT_DIR}/infrastructure/ansible/preflight-check.yml"
fi

echo "=== Seeding ${RECORDS} normalized records into ${TECH} ==="
run_sliced python3 -m benchmarks.common.seed --technology "$TECH" --records "$RECORDS"

IFS=',' read -ra TEST_LIST <<< "$TESTS"

for run_id in $(seq 1 "$RUNS"); do
  for t in "${TEST_LIST[@]}"; do
    case "$t" in
      1)
        echo "=== [Run ${run_id}/${RUNS}] Test 1: Baseline (1-node) ==="
        for wl in read write mixed; do
          run_sliced python3 -m benchmarks.read.run_baseline \
            --technology "$TECH" --hosts 10.10.0.11 --test-id test1_baseline \
            --workload "$wl" --clients 16 --duration 60 --warmup 15 \
            --records "$RECORDS" --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
            --out-dir "${ROOT_DIR}/results/raw"
        done
        ;;
      2)
        echo "=== [Run ${run_id}/${RUNS}] Test 2: Replication Propagation ==="
        run_sliced python3 -m benchmarks.replication.run_replication \
          --technology "$TECH" --count 500 --records "$RECORDS" --run-id "$run_id" \
          --profile "$PROFILE" --network "$NETWORK" --out-dir "${ROOT_DIR}/results/raw"
        ;;
      3)
        echo "=== [Run ${run_id}/${RUNS}] Test 3: Distributed Non-Overlapping Writes ==="
        run_sliced python3 -m benchmarks.write.run_distributed_write \
          --technology "$TECH" --clients-per-node 8 --duration 60 --warmup 15 \
          --records "$RECORDS" --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
          --out-dir "${ROOT_DIR}/results/raw"
        ;;
      4)
        echo "=== [Run ${run_id}/${RUNS}] Test 4: Conflict Resolution ==="
        run_sliced python3 -m benchmarks.conflict.run_conflict \
          --technology "$TECH" --hot-keys 100 --rounds 5 --records "$RECORDS" \
          --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
          --out-dir "${ROOT_DIR}/results/raw"
        if [[ "$TECH" == "pgedge" ]]; then
          run_sliced python3 -m benchmarks.conflict.run_conflict \
            --technology pgedge --hot-keys 100 --rounds 5 --records "$RECORDS" \
            --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
            --delta-apply --out-dir "${ROOT_DIR}/results/raw"
        fi
        ;;
      5)
        echo "=== [Run ${run_id}/${RUNS}] Test 5: Network Partition ==="
        if [[ "$TECH" == "cassandra" ]]; then
          for cl in LOCAL_QUORUM LOCAL_ONE; do
            run_sliced python3 "${ROOT_DIR}/benchmarks/network-partition/run_partition.py" \
              --technology cassandra --cassandra-cl "$cl" --duration 120 --clients-per-node 4 \
              --records "$RECORDS" --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
              --leave-partitioned --out-dir "${ROOT_DIR}/results/raw"
            run_sliced python3 -m benchmarks.recovery.run_recovery \
              --technology cassandra --cassandra-cl "$cl" --records "$RECORDS" \
              --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
              --out-dir "${ROOT_DIR}/results/raw"
          done
        else
          run_sliced python3 "${ROOT_DIR}/benchmarks/network-partition/run_partition.py" \
            --technology "$TECH" --duration 120 --clients-per-node 4 \
            --records "$RECORDS" --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
            --leave-partitioned --out-dir "${ROOT_DIR}/results/raw"
        fi
        ;;
      6)
        if [[ "$TECH" != "cassandra" ]]; then
          echo "=== [Run ${run_id}/${RUNS}] Test 6: Recovery Performance ==="
          run_sliced python3 -m benchmarks.recovery.run_recovery \
            --technology "$TECH" --records "$RECORDS" --run-id "$run_id" \
            --profile "$PROFILE" --network "$NETWORK" --out-dir "${ROOT_DIR}/results/raw"
        fi
        ;;
      7)
        echo "=== [Run ${run_id}/${RUNS}] Test 7: Scalability (1, 2, 3 nodes) ==="
        run_sliced python3 -m benchmarks.read.run_baseline \
          --technology "$TECH" --hosts 10.10.0.11 --test-id test7_scale_1n \
          --workload mixed --clients 24 --duration 60 --warmup 15 \
          --records "$RECORDS" --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
          --out-dir "${ROOT_DIR}/results/raw"
        run_sliced python3 -m benchmarks.read.run_baseline \
          --technology "$TECH" --hosts 10.10.0.11,10.10.0.12 --test-id test7_scale_2n \
          --workload mixed --clients 24 --duration 60 --warmup 15 \
          --records "$RECORDS" --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
          --out-dir "${ROOT_DIR}/results/raw"
        run_sliced python3 -m benchmarks.read.run_baseline \
          --technology "$TECH" --hosts 10.10.0.11,10.10.0.12,10.10.0.13 --test-id test7_scale_3n \
          --workload mixed --clients 24 --duration 60 --warmup 15 \
          --records "$RECORDS" --run-id "$run_id" --profile "$PROFILE" --network "$NETWORK" \
          --out-dir "${ROOT_DIR}/results/raw"
        ;;
      *)
        echo "Unknown test number: $t" >&2
        exit 1
        ;;
    esac
  done
done

echo "=== Aggregating raw JSON results into CSV summaries ==="
bash "${SCRIPT_DIR}/collect-results.sh"
