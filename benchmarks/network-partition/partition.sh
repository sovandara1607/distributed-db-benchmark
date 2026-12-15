#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-}"
SSH_USER="${ANSIBLE_USER:-ubuntu}"
NODE_A="10.10.0.11"
NODE_B="10.10.0.12"
NODE_C="10.10.0.13"
BENCH_MON="10.10.0.14"

usage() {
  cat <<EOF
Usage: $0 <isolate|heal|status>

Simulates a peer-scoped network partition isolating Node C (10.10.0.13) from
Nodes A & B (10.10.0.11, 10.10.0.12) using a custom iptables chain EDGE_PARTITION.
Traffic to/from Server D / bench-mon (${BENCH_MON}) is preserved so SSH,
workload injection, and Prometheus scraping continue uninterrupted.
EOF
  exit 1
}

run_ssh() {
  local host="$1"
  shift
  ssh -o BatchMode=yes -o StrictHostKeyChecking=no "${SSH_USER}@${host}" "$@"
}

case "$ACTION" in
  isolate)
    echo "=== Isolating Node C (${NODE_C}) from Peers (${NODE_A}, ${NODE_B}) ==="
    run_ssh "$NODE_C" "sudo bash -s" <<EOF
set -euo pipefail
iptables -N EDGE_PARTITION 2>/dev/null || iptables -F EDGE_PARTITION
iptables -C INPUT -j EDGE_PARTITION 2>/dev/null || iptables -I INPUT 1 -j EDGE_PARTITION
iptables -C OUTPUT -j EDGE_PARTITION 2>/dev/null || iptables -I OUTPUT 1 -j EDGE_PARTITION
# Explicitly preserve Server D (bench-mon) before peer drops
iptables -A EDGE_PARTITION -s ${BENCH_MON} -j RETURN
iptables -A EDGE_PARTITION -d ${BENCH_MON} -j RETURN
iptables -A EDGE_PARTITION -s ${NODE_A} -j DROP
iptables -A EDGE_PARTITION -d ${NODE_A} -j DROP
iptables -A EDGE_PARTITION -s ${NODE_B} -j DROP
iptables -A EDGE_PARTITION -d ${NODE_B} -j DROP
conntrack -D -s ${NODE_A} 2>/dev/null || true
conntrack -D -d ${NODE_A} 2>/dev/null || true
conntrack -D -s ${NODE_B} 2>/dev/null || true
conntrack -D -d ${NODE_B} 2>/dev/null || true
EOF
    for peer in "$NODE_A" "$NODE_B"; do
      run_ssh "$peer" "sudo bash -s" <<EOF
set -euo pipefail
iptables -N EDGE_PARTITION 2>/dev/null || iptables -F EDGE_PARTITION
iptables -C INPUT -j EDGE_PARTITION 2>/dev/null || iptables -I INPUT 1 -j EDGE_PARTITION
iptables -C OUTPUT -j EDGE_PARTITION 2>/dev/null || iptables -I OUTPUT 1 -j EDGE_PARTITION
iptables -A EDGE_PARTITION -s ${NODE_C} -j DROP
iptables -A EDGE_PARTITION -d ${NODE_C} -j DROP
conntrack -D -s ${NODE_C} 2>/dev/null || true
conntrack -D -d ${NODE_C} 2>/dev/null || true
EOF
    done
    echo "Node C peer isolation ACTIVE. Server D connectivity preserved."
    ;;

  heal)
    echo "=== Healing Network Partition on Nodes A, B, and C ==="
    for host in "$NODE_A" "$NODE_B" "$NODE_C"; do
      run_ssh "$host" "sudo bash -s" <<'EOF'
set -euo pipefail
iptables -D INPUT -j EDGE_PARTITION 2>/dev/null || true
iptables -D OUTPUT -j EDGE_PARTITION 2>/dev/null || true
iptables -F EDGE_PARTITION 2>/dev/null || true
iptables -X EDGE_PARTITION 2>/dev/null || true
EOF
    done
    run_ssh "$NODE_C" "ping -c 1 -W 2 ${NODE_A} >/dev/null && ping -c 1 -W 2 ${NODE_B} >/dev/null"
    echo "Network partition HEALED; peer connectivity verified."
    ;;

  status)
    for host in "$NODE_A" "$NODE_B" "$NODE_C"; do
      echo "--- ${host} EDGE_PARTITION ---"
      run_ssh "$host" "sudo iptables -L EDGE_PARTITION -n -v 2>/dev/null || echo 'Not active'"
    done
    ;;

  *)
    usage
    ;;
esac
