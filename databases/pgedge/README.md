# pgEdge (Spock) Deployment Guide

## Architecture Summary
- **Engine & Replication:** PostgreSQL `17.2` (patched from source) + `pgEdge/spock` multi-master logical replication extension.
- **Why Source Build:** Spock requires version-specific PostgreSQL core hooks (`spock/patches/17/*.diff`). Compiling from official upstream PostgreSQL source + `pgEdge/spock` GitHub avoids requiring a commercial pgEdge Enterprise subscription certificate (`client.crt`). *(Researchers with an evaluation certificate may swap to `pgedge-enterprise-postgres-17` + `pgedge-postgresql-17-spock` via `downloads.pgedge.com`.)*
- **Topology:**
  - **3-Node Multi-Master (Default):** Full-mesh 6-subscription logical replication (`node-a ↔ node-b ↔ node-c ↔ node-a`).
  - **Single-Node Baseline (`-e single_node=true`):** Initializes PostgreSQL on `node-a` without Spock subscriptions for **Test 1**.
- **Conflict Resolution:**
  - `track_commit_timestamp = on`
  - `spock.conflict_resolution = 'last_update_wins'`
  - Companion `edge_counters` table configured with `log_old_value = true, delta_apply_function = spock.delta_apply` for CRDT-like numeric counter convergence testing.
- **Observability:** `postgres_exporter` (`v0.15.0`) on `:9187` with `monitoring/exporters/postgres_spock_queries.yaml`.

## Usage
```bash
# Deploy 3-node multi-master pgEdge cluster
./scripts/deploy.sh pgedge --reset --profile 8gb

# Deploy single-node baseline (Test 1)
ansible-playbook -i infrastructure/ansible/inventory.ini databases/pgedge/deploy.yml -e single_node=true
```
