#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-}"
shift || true

IFACE="eth1"
RTT="30ms"
JITTER="5ms"
PEERS="10.10.0.11,10.10.0.12,10.10.0.13"

usage() {
  cat <<EOF
Usage:
  $0 enable  [--iface eth1] [--rtt 30ms] [--jitter 5ms] [--peers 10.10.0.11,10.10.0.12,10.10.0.13]
  $0 disable [--iface eth1]
  $0 status  [--iface eth1]

Applies tc netem egress delay ONLY to inter-node peer traffic among --peers
(half of target RTT per direction) while keeping Server D (10.10.0.14) SSH
and Prometheus scraping unshaped.
EOF
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --iface) IFACE="${2:-}"; shift 2 ;;
    --rtt) RTT="${2:-}"; shift 2 ;;
    --jitter) JITTER="${2:-}"; shift 2 ;;
    --peers) PEERS="${2:-}"; shift 2 ;;
    -h|--help) usage ;;
    *) echo "Unknown argument: $1" >&2; usage ;;
  esac
done

half_time() {
  local val="$1"
  if [[ "$val" =~ ^([0-9]+(\.[0-9]+)?)ms$ ]]; then
    awk -v n="${BASH_REMATCH[1]}" 'BEGIN { printf "%.2fms", n / 2.0 }'
  else
    echo "ERROR: Expected milliseconds value like 30ms, got: $val" >&2
    exit 1
  fi
}

case "$ACTION" in
  enable)
    ONE_WAY_DELAY="$(half_time "$RTT")"
    ONE_WAY_JITTER="$(half_time "$JITTER")"

    # Clear existing root qdisc idempotently
    tc qdisc del dev "$IFACE" root 2>/dev/null || true

    # Root prio qdisc: bands 1,2 = unshaped default/management; band 3 = netem peer band
    tc qdisc add dev "$IFACE" root handle 1: prio bands 3 priomap 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0
    tc qdisc add dev "$IFACE" parent 1:3 handle 30: netem delay "$ONE_WAY_DELAY" "$ONE_WAY_JITTER" distribution normal

    LOCAL_IPS="$(hostname -I 2>/dev/null || true)"
    IFS=',' read -ra PEER_ARRAY <<< "$PEERS"
    for ip in "${PEER_ARRAY[@]}"; do
      ip="$(echo "$ip" | xargs)"
      [[ -z "$ip" ]] && continue
      # Skip shaping traffic destined to self
      if [[ " $LOCAL_IPS " == *" $ip "* ]]; then
        continue
      fi
      tc filter add dev "$IFACE" protocol ip parent 1:0 prio 1 u32 match ip dst "${ip}/32" flowid 1:3
    done
    echo "Enabled WAN emulation on ${IFACE}: target RTT=${RTT} ± ${JITTER} (egress ${ONE_WAY_DELAY} ± ${ONE_WAY_JITTER} toward peers)."
    ;;
  disable)
    tc qdisc del dev "$IFACE" root 2>/dev/null || true
    echo "Disabled WAN emulation on ${IFACE} (restored 1 Gbps LAN baseline)."
    ;;
  status)
    echo "=== tc qdisc (${IFACE}) ==="
    tc -s qdisc show dev "$IFACE"
    echo "=== tc filter (${IFACE}) ==="
    tc filter show dev "$IFACE"
    ;;
  *)
    usage
    ;;
esac
