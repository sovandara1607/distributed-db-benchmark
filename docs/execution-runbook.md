# Phase 6 Live Execution Runbook

This runbook documents the exact command sequence for executing the controlled benchmarking laboratory across four provisioned **Ubuntu Server 24.04 LTS** hosts (`node-a`, `node-b`, `node-c`, `bench-mon`).

> **Research Integrity Rule:** Never fabricate results or run multiple database candidates concurrently. Always deploy, benchmark, verify, and reset **one candidate at a time**.

---

## 1. Prerequisites & Secrets Configuration (Control Workstation / Server D)

1. Edit [infrastructure/ansible/inventory.ini](../infrastructure/ansible/inventory.ini):
   - Verify private IPs (`10.10.0.11–14`) and `private_iface` (e.g., `eth1`).
   - Select uniform `hardware_profile=8gb` (recommended) or `hardware_profile=4gb` (fallback).
   - Replace `admin_cidr=REPLACE_WITH_YOUR_IP/32` with your workstation's static public IP/CIDR.
2. Create an environment file (excluded by `.gitignore`) on Server D (`bench-mon`):

```bash
cd distributed-db-benchmark
cat <<'EOF' > .env
export PGEDGE_USER=bench
export PGEDGE_PASS='ChangeMe_PgEdge2026!'
export COUCH_USER=admin
export COUCH_PASS='ChangeMe_Couch2026!'
export COUCH_COOKIE='ChangeMe_CouchCookie2026'
export CASSANDRA_KS=edge_bench
export TIDB_USER=bench
export TIDB_PASS='ChangeMe_TiDB2026!'
export GALERA_USER=bench
export GALERA_PASS='ChangeMe_Galera2026!'
export GALERA_SST_PASS='ChangeMe_Sst2026!'
export MYSQL_EXPORTER_PASS='ChangeMe_Exp2026!'
EOF
chmod 600 .env
source .env
```

3. Install Python dependencies on Server D (`bench-mon`):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r benchmarks/requirements.txt
```

---

## 2. Infrastructure & Monitoring Bootstrap (Phases 2 & 3)

Run from the repository root with Ansible installed:

```bash
# 2.1 Prepare OS, chrony NTP, sysctl, limits, SSH hardening, and UFW firewall
ansible-playbook -i infrastructure/ansible/inventory.ini infrastructure/ansible/site-prepare.yml \
  -e apply_firewall=true

# 2.2 Run pre-flight validation (verifies Ubuntu 24.04, <2ms clock skew, and fio/iperf3 hints)
ansible-playbook -i infrastructure/ansible/inventory.ini infrastructure/ansible/preflight-check.yml \
  --tags all,io_net_baseline

# 2.3 Deploy Node Exporters (all hosts) + Prometheus, Pushgateway, Grafana (bench-mon)
ansible-playbook -i infrastructure/ansible/inventory.ini monitoring/deploy-monitoring.yml

# 2.4 Verify monitoring endpoints on bench-mon
curl -sf http://10.10.0.14:9090/-/healthy && echo "Prometheus OK"
curl -sf http://10.10.0.14:9091/-/healthy && echo "Pushgateway OK"
curl -sf http://10.10.0.14:3000/api/health && echo "Grafana OK"
```

> **Recommended:** Take a clean VM snapshot of all four hosts at this exact point before deploying the first database candidate.

---

## 3. Per-Candidate Experiment Loop (Tests 1–7)

Execute the workflow below **independently** for each candidate in order:
`pgedge` → `couchdb` → `cassandra` → `tidb` → `mariadb-galera`

Set the target hardware profile (`PROFILE=8gb` or `PROFILE=4gb`):

```bash
PROFILE="8gb"
CANDIDATE="pgedge"   # repeat for: couchdb, cassandra, tidb, mariadb-galera
```

### Stage A — Test 1: Single-Node Baseline (Replication Disabled)

```bash
# Wipe prior DB state and deploy single-node baseline on node-a
./scripts/deploy.sh "${CANDIDATE}" --reset --profile "${PROFILE}" --single-node

# Execute Test 1 (Read, Write, Mixed × 3 repetitions)
./scripts/benchmark.sh "${CANDIDATE}" --tests 1 --runs 3 --profile "${PROFILE}" --records 100000

# Optional Stage A2: Native engine saturation baseline (pgbench / sysbench / cassandra-stress)
bash benchmarks/read/native_wrappers.sh "${CANDIDATE}" 10.10.0.11 60 16
```

### Stage B — Tests 2–7: Full 3-Node Cluster (1 Gbps Private LAN Baseline)

```bash
# Wipe single-node state and deploy full 3-node cluster + verify replication
./scripts/deploy.sh "${CANDIDATE}" --reset --profile "${PROFILE}"

# Execute Tests 2, 3, 4, 5, 6, 7 × 3 repetitions each
./scripts/benchmark.sh "${CANDIDATE}" \
  --tests 2,3,4,5,6,7 \
  --runs 3 \
  --profile "${PROFILE}" \
  --network lan-1gbps-0ms \
  --records 100000
```

> **Note on Cassandra:** `scripts/benchmark.sh` automatically executes Tests 5 & 6 twice for Cassandra—once at `LOCAL_QUORUM` (CP mode) and once at `LOCAL_ONE` (AP offline-write mode).

### Stage C — Optional Simulated Edge WAN Pass (`30ms ± 5ms` RTT)

```bash
# Enable peer-only tc netem delay on Nodes A, B, and C (preserves Server D monitoring)
ansible db_nodes -i infrastructure/ansible/inventory.ini -b -m shell \
  -a "/usr/local/sbin/wan-emulation.sh enable --iface eth1 --rtt 30ms --jitter 5ms"

# Re-run distributed/replication/conflict/partition/recovery tests under emulated WAN
./scripts/benchmark.sh "${CANDIDATE}" \
  --tests 2,3,4,5,6 \
  --runs 3 \
  --profile "${PROFILE}" \
  --network wan-emulated-30ms \
  --records 100000

# Restore 1 Gbps LAN baseline
ansible db_nodes -i infrastructure/ansible/inventory.ini -b -m shell \
  -a "/usr/local/sbin/wan-emulation.sh disable --iface eth1"
```

---

## 4. Aggregation, Chart Generation & Report Assembly (Phase 7)

After all five candidates have completed Stage A and Stage B (and optional Stage C):

```bash
# 4.1 Re-aggregate all raw JSON records into CSV summaries
./scripts/collect-results.sh results/raw results/processed

# 4.2 Generate 6 publication-quality comparison charts + Markdown summary tables
python3 scripts/generate_charts.py \
  --agg-csv results/processed/aggregated_stats.csv \
  --charts-dir results/charts \
  --tables-md results/processed/report_tables.md
```

Copy the generated tables from `results/processed/report_tables.md` into **Section 8** of [reports/final-research-report.md](../reports/final-research-report.md) and update Sections 8–12 with your empirical findings.

---

## 5. Failure, Error & Evidence Capture Checklist

During and after each candidate run, archive diagnostic evidence alongside `results/raw/`:

- **Linux OOM Events (all nodes):** `ansible db_nodes -i infrastructure/ansible/inventory.ini -b -m shell -a "dmesg -T | grep -i -E 'oom|killed process' || true"`
- **pgEdge (Spock):** `SELECT * FROM spock.exception_log;` and `SELECT * FROM spock.subscription_stats;`
- **Apache CouchDB:** Inspect unresolved `_conflicts` counts and `GET /_scheduler/jobs`
- **Apache Cassandra:** `nodetool status`, `nodetool tpstats`, and `TotalHints` JMX counters
- **TiDB:** `tiup cluster display tidb-edge` and TiKV/TiDB logs under `/tidb-deploy/*/log/`
- **MariaDB Galera:** `SHOW STATUS LIKE 'wsrep_%';` (`wsrep_local_cert_failures`, `wsrep_flow_control_paused`, `wsrep_cluster_status`)
