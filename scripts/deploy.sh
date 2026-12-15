#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
INVENTORY="${ROOT_DIR}/infrastructure/ansible/inventory.ini"

CANDIDATE="${1:-}"
shift || true

RESET_FIRST=false
PROFILE="4gb"
SINGLE_NODE=false

usage() {
  cat <<EOF
Usage: $0 <pgedge|couchdb|cassandra|tidb|mariadb-galera> [--reset] [--profile 8gb|4gb] [--single-node]

Deploys a single database candidate independently onto the 3-node edge cluster
and runs its end-to-end verification script.
EOF
  exit 1
}

case "$CANDIDATE" in
  pgedge|couchdb|cassandra|tidb|mariadb-galera) ;;
  *) usage ;;
esac

while [[ $# -gt 0 ]]; do
  case "$1" in
    --reset) RESET_FIRST=true; shift ;;
    --profile) PROFILE="${2:-4gb}"; shift 2 ;;
    --single-node) SINGLE_NODE=true; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown option: $1" >&2; usage ;;
  esac
done

if [[ "$PROFILE" != "8gb" && "$PROFILE" != "4gb" ]]; then
  echo "ERROR: --profile must be '8gb' or '4gb'." >&2
  exit 1
fi

if [[ "$RESET_FIRST" == true ]]; then
  echo "=== Step 1: Running clean-slate node reset (confirm_wipe=true) ==="
  ansible-playbook -i "$INVENTORY" "${ROOT_DIR}/infrastructure/ansible/reset-nodes.yml" -e "confirm_wipe=true"
  if [[ -d "${HOME}/.tiup/storage/cluster/clusters/tidb-edge" ]]; then
    "${HOME}/.tiup/bin/tiup" cluster destroy tidb-edge --yes || true
  fi
fi

echo "=== Step 2: Deploying ${CANDIDATE} (profile=${PROFILE}, single_node=${SINGLE_NODE}) ==="
ansible-playbook -i "$INVENTORY" "${ROOT_DIR}/databases/${CANDIDATE}/deploy.yml" \
  -e "hardware_profile=${PROFILE}" \
  -e "single_node=${SINGLE_NODE}"

if [[ "$SINGLE_NODE" == false ]]; then
  echo "=== Step 3: Verifying ${CANDIDATE} cluster health & replication ==="
  bash "${ROOT_DIR}/databases/${CANDIDATE}/verify.sh"
else
  echo "Single-node mode deployed; skipping 3-node replication verification."
fi
