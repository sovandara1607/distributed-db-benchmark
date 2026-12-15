#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

IP_A=""
IP_B=""
IP_C=""
IP_D=""
ADMIN_IP=""
PRIV_IFACE=""
PROFILE="4gb"
SKIP_APT=false

usage() {
  cat <<EOF
Usage: $0 [options]

One-command setup for Server D (bench-mon):
  1. Installs Ansible, python3-venv, and Python benchmark dependencies
  2. Auto-detects bench-mon's private IP, VPC subnet, NIC, and your SSH IP
  3. Maps node-a, node-b, node-c, and bench-mon IPs across all repo configs
  4. Generates .env credentials

Options:
  --node-a <IP>     Private IP of node-a (prompts if omitted)
  --node-b <IP>     Private IP of node-b (prompts if omitted)
  --node-c <IP>     Private IP of node-c (prompts if omitted)
  --admin-ip <IP>   Your Mac/workstation public IP (auto-detected from SSH_CLIENT if omitted)
  --profile 4gb|8gb Hardware profile (default: 4gb)
  --skip-apt        Skip apt/pip installation (useful for dry-runs)
EOF
  exit 0
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --node-a) IP_A="${2:-}"; shift 2 ;;
    --node-b) IP_B="${2:-}"; shift 2 ;;
    --node-c) IP_C="${2:-}"; shift 2 ;;
    --admin-ip) ADMIN_IP="${2:-}"; shift 2 ;;
    --profile) PROFILE="${2:-4gb}"; shift 2 ;;
    --skip-apt) SKIP_APT=true; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown option: $1" >&2; usage ;;
  esac
done

cd "$ROOT_DIR"

# 1. Auto-detect bench-mon private interface & private IP (10.x.x.x)
if command -v ip >/dev/null 2>&1; then
  DETECTED_LINE="$(ip -o -4 addr show 2>/dev/null | awk '$4 ~ /^10\./ {print $2, $4; exit}' || true)"
  if [[ -n "$DETECTED_LINE" ]]; then
    PRIV_IFACE="$(echo "$DETECTED_LINE" | awk '{print $1}')"
    IP_D="$(echo "$DETECTED_LINE" | awk '{print $2}' | cut -d/ -f1)"
  fi
fi

# 2. Auto-detect workstation IP from active SSH session
if [[ -z "$ADMIN_IP" && -n "${SSH_CLIENT:-}" ]]; then
  ADMIN_IP="${SSH_CLIENT%% *}"
fi

# 3. Prompt only for missing values
echo "=== Distributed DB Benchmark: Server D (bench-mon) Setup ==="
[[ -n "$IP_A" ]] || read -rp "Enter node-a Private IPv4: " IP_A
[[ -n "$IP_B" ]] || read -rp "Enter node-b Private IPv4: " IP_B
[[ -n "$IP_C" ]] || read -rp "Enter node-c Private IPv4: " IP_C
[[ -n "$IP_D" ]] || read -rp "Enter bench-mon Private IPv4: " IP_D
[[ -n "$PRIV_IFACE" ]] || read -rp "Enter private network interface [eth1]: " PRIV_IFACE
PRIV_IFACE="${PRIV_IFACE:-eth1}"
[[ -n "$ADMIN_IP" ]] || read -rp "Enter your Mac/Workstation Public IP (for SSH firewall): " ADMIN_IP

VPC_SUBNET=""
if command -v ip >/dev/null 2>&1; then
  VPC_SUBNET="$(ip -o -4 route show dev "$PRIV_IFACE" proto kernel 2>/dev/null | awk '{print $1; exit}' || true)"
fi
VPC_SUBNET="${VPC_SUBNET:-10.0.0.0/8}"
MYSQL_NET="$(echo "$IP_A" | cut -d. -f1-2).%"

echo "Detected: iface=${PRIV_IFACE}, bench-mon=${IP_D}, subnet=${VPC_SUBNET}, admin=${ADMIN_IP}/32, profile=${PROFILE}"

# 4. Install Ansible & Python dependencies
if [[ "$SKIP_APT" == false ]]; then
  echo "=== Installing Ansible & Python dependencies ==="
  sudo apt-get update
  sudo apt-get install -y ansible python3-venv python3-pip
  python3 -m venv .venv
  # shellcheck disable=SC1091
  source .venv/bin/activate
  pip install --upgrade pip
  pip install -r benchmarks/requirements.txt
fi

# 5. Update cluster IPs, VPC subnet, and hardware profile across configs
echo "=== Updating cluster IPs and profile across repository configs ==="
export IP_A IP_B IP_C IP_D ADMIN_IP PRIV_IFACE PROFILE VPC_SUBNET MYSQL_NET
python3 - <<'PY'
import os, pathlib

mapping = {
    "10.10.0.11": os.environ["IP_A"],
    "10.10.0.12": os.environ["IP_B"],
    "10.10.0.13": os.environ["IP_C"],
    "10.10.0.14": os.environ["IP_D"],
    "10.10.0.0/24": os.environ["VPC_SUBNET"],
    "10.10.0.%": os.environ["MYSQL_NET"],
    "REPLACE_WITH_YOUR_IP/32": os.environ["ADMIN_IP"] + "/32",
    "private_iface=eth1": "private_iface=" + os.environ["PRIV_IFACE"],
    "hardware_profile=4gb": "hardware_profile=" + os.environ["PROFILE"],
    "hardware_profile=8gb": "hardware_profile=" + os.environ["PROFILE"],
}

for folder in ("infrastructure", "monitoring", "databases", "benchmarks", "scripts"):
    for p in pathlib.Path(folder).rglob("*"):
        if p.name == "setup-bench-mon.sh":
            continue
        if p.is_file() and p.suffix in {".ini", ".yml", ".yaml", ".j2", ".json", ".sh", ".py", ".sql"}:
            txt = p.read_text(encoding="utf-8")
            updated = txt
            for old, new in mapping.items():
                updated = updated.replace(old, new)
            if updated != txt:
                p.write_text(updated, encoding="utf-8")
                print(f"  updated {p}")
PY

# 6. Create .env file matching schema/exporter defaults
if [[ ! -f .env ]]; then
  cat <<EOF > .env
export PROFILE=${PROFILE}
export NODE_A_IP=${IP_A}
export NODE_B_IP=${IP_B}
export NODE_C_IP=${IP_C}
export BENCH_MON_IP=${IP_D}

export PGEDGE_USER=bench
export PGEDGE_PASS='BenchEdge2026!'
export COUCH_USER=admin
export COUCH_PASS='BenchEdge2026!'
export COUCH_COOKIE='edge_bench_cookie_2026'
export CASSANDRA_KS=edge_bench
export TIDB_USER=bench
export TIDB_PASS='BenchEdge2026!'
export GALERA_USER=bench
export GALERA_PASS='BenchEdge2026!'
export GALERA_SST_PASS='SstEdge2026!'
export MYSQL_EXPORTER_PASS='ExporterEdge2026!'
EOF
  chmod 600 .env
  echo "Created .env (permissions 600)."
fi

echo ""
echo "Setup complete! Load your environment now with:"
echo "  source .env && source .venv/bin/activate"
