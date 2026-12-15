#!/usr/bin/env bash
set -euo pipefail

ROLE=""
ADMIN_CIDR=""
PRIVATE_SUBNET="10.10.0.0/24"

usage() {
  cat <<EOF
Usage: $0 --role <db-node|bench-mon> [--admin-cidr <CIDR>] [--private-subnet <CIDR>]

Configures idempotent UFW firewall rules ensuring zero public exposure of
database or Prometheus exporter ports (including CouchDB port 17986).
EOF
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --role)
      ROLE="${2:-}"
      shift 2
      ;;
    --admin-cidr)
      ADMIN_CIDR="${2:-}"
      shift 2
      ;;
    --private-subnet)
      PRIVATE_SUBNET="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      ;;
  esac
done

if [[ "$ROLE" != "db-node" && "$ROLE" != "bench-mon" ]]; then
  echo "ERROR: --role must be 'db-node' or 'bench-mon'." >&2
  usage
fi

if [[ -z "$ADMIN_CIDR" || "$ADMIN_CIDR" == "REPLACE_WITH_YOUR_IP/32" ]]; then
  echo "WARNING: --admin-cidr not set; restricting SSH (22/tcp) to ${PRIVATE_SUBNET} only." >&2
  ADMIN_CIDR=""
fi

if ! command -v ufw >/dev/null 2>&1; then
  echo "ERROR: ufw is not installed." >&2
  exit 1
fi

echo "Configuring UFW for role=${ROLE}, private_subnet=${PRIVATE_SUBNET}"

ufw --force reset
ufw default deny incoming
ufw default allow outgoing

# SSH access: private subnet + explicit admin CIDR if provided
ufw allow from "$PRIVATE_SUBNET" to any port 22 proto tcp comment "SSH from private subnet"
if [[ -n "$ADMIN_CIDR" ]]; then
  ufw allow from "$ADMIN_CIDR" to any port 22 proto tcp comment "SSH from researcher CIDR"
fi

# NTP (chrony) within private subnet
ufw allow from "$PRIVATE_SUBNET" to any port 123 proto udp comment "Chrony NTP private subnet"

# Node Exporter (all hosts, private subnet only)
ufw allow from "$PRIVATE_SUBNET" to any port 9100 proto tcp comment "Node Exporter private subnet"

if [[ "$ROLE" == "db-node" ]]; then
  # pgEdge (Spock) + postgres_exporter
  ufw allow from "$PRIVATE_SUBNET" to any port 5432 proto tcp comment "PostgreSQL / pgEdge Spock"
  ufw allow from "$PRIVATE_SUBNET" to any port 9187 proto tcp comment "postgres_exporter"

  # Apache CouchDB + native Prometheus endpoint (unauthenticated side-channel port)
  ufw allow from "$PRIVATE_SUBNET" to any port 5984 proto tcp comment "CouchDB HTTP/Replication"
  ufw allow from "10.10.0.14" to any port 17986 proto tcp comment "CouchDB Prometheus (bench-mon only)"

  # Apache Cassandra + JMX Exporter
  ufw allow from "$PRIVATE_SUBNET" to any port 9042 proto tcp comment "Cassandra CQL"
  ufw allow from "$PRIVATE_SUBNET" to any port 7000 proto tcp comment "Cassandra storage"
  ufw allow from "$PRIVATE_SUBNET" to any port 7001 proto tcp comment "Cassandra TLS storage"
  ufw allow from "$PRIVATE_SUBNET" to any port 7070 proto tcp comment "Cassandra JMX Exporter"

  # TiDB + PD + TiKV + native Prometheus endpoints
  ufw allow from "$PRIVATE_SUBNET" to any port 4000 proto tcp comment "TiDB SQL"
  ufw allow from "$PRIVATE_SUBNET" to any port 10080 proto tcp comment "TiDB status/metrics"
  ufw allow from "$PRIVATE_SUBNET" to any port 2379 proto tcp comment "PD client/metrics"
  ufw allow from "$PRIVATE_SUBNET" to any port 2380 proto tcp comment "PD peer"
  ufw allow from "$PRIVATE_SUBNET" to any port 20160 proto tcp comment "TiKV Raft"
  ufw allow from "$PRIVATE_SUBNET" to any port 20180 proto tcp comment "TiKV status/metrics"

  # MariaDB Galera + mysqld_exporter
  ufw allow from "$PRIVATE_SUBNET" to any port 3306 proto tcp comment "MariaDB SQL"
  ufw allow from "$PRIVATE_SUBNET" to any port 4567 proto tcp comment "Galera TCP"
  ufw allow from "$PRIVATE_SUBNET" to any port 4567 proto udp comment "Galera UDP"
  ufw allow from "$PRIVATE_SUBNET" to any port 4568 proto tcp comment "Galera IST"
  ufw allow from "$PRIVATE_SUBNET" to any port 4444 proto tcp comment "Galera SST"
  ufw allow from "$PRIVATE_SUBNET" to any port 9104 proto tcp comment "mysqld_exporter"
else
  # bench-mon (Server D): Prometheus, Pushgateway, Grafana (private / SSH tunnel only)
  ufw allow from "$PRIVATE_SUBNET" to any port 9090 proto tcp comment "Prometheus internal"
  ufw allow from "$PRIVATE_SUBNET" to any port 9091 proto tcp comment "Pushgateway internal"
  if [[ -n "$ADMIN_CIDR" ]]; then
    ufw allow from "$ADMIN_CIDR" to any port 3000 proto tcp comment "Grafana from researcher CIDR"
  fi
  ufw allow from "$PRIVATE_SUBNET" to any port 3000 proto tcp comment "Grafana private subnet"
fi

ufw --force enable
ufw status verbose
