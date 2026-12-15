# Distributed Database Benchmarking and Edge Computing Research

**Primary Research Question:**
> *"Can open-source distributed database technologies provide comparable or better performance, reliability, data synchronization, and offline recovery capabilities than pgEdge for edge computing environments?"*

This repository contains the architecture specifications, infrastructure automation, deployment configurations, observability stack, workload harnesses, and analysis framework for evaluating **pgEdge (Spock)** against four independent, non-PostgreSQL open-source distributed database systems on identical Ubuntu Server 24.04 LTS infrastructure.

---

## Evaluated Technologies

| Role | Technology | Target Release (Ubuntu 24.04 LTS) | Replication & Consistency Paradigm | Official Reference |
| :--- | :--- | :--- | :--- | :--- |
| **Reference** | **pgEdge (Spock)** | PostgreSQL 17/18 + Spock 5.0 / 6.0 | Asynchronous multi-master logical WAL replication; eventual consistency; `last_update_wins` & CRDT-like `delta_apply` | [pgEdge](https://www.pgedge.com/) / [Spock GitHub](https://github.com/pgEdge/spock) |
| **Alternative 1** | **Apache CouchDB** | CouchDB 3.5.x (3.5.4) | Asynchronous peer-to-peer MVCC `_replicator`; offline-first; revision-tree `_conflicts` preservation | [couchdb.apache.org](https://couchdb.apache.org/) |
| **Alternative 2** | **Apache Cassandra** | Cassandra 5.0.x (5.0.9) + OpenJDK 17 | Masterless Dynamo ring (`RF=3`); tunable per-query consistency (`ONE`, `QUORUM`, `ALL`); LWW & hinted handoff | [cassandra.apache.org](https://cassandra.apache.org/) |
| **Alternative 3** | **TiDB** | TiDB v8.5 LTS (TiDB + PD + TiKV) | Synchronous Raft consensus + distributed ACID 2PC; strong consistency; pessimistic/optimistic conflict abort | [pingcap.com](https://www.pingcap.com/) |
| **Alternative 4** | **MariaDB Galera Cluster** | MariaDB 11.8 LTS + Galera 4 | Virtually synchronous write-set replication (`wsrep`); optimistic certification rollback; Primary Component quorum | [mariadb.com](https://mariadb.com/) |

---

## Repository Structure

```text
distributed-db-benchmark/
├── README.md                           # Project entry point, hardware summary, and phase checklist
├── docs/                               # Phase 1 Technical Documentation Suite
│   ├── research-overview.md            # Research objectives, evaluation criteria, and integrity rules
│   ├── architecture.md                 # 4-server topology, port/firewall matrix, partition & DB architectures
│   ├── infrastructure.md               # Hardware profiles, OS tuning, chrony NTP, clean-slate reset
│   ├── methodology.md                  # Normalized & native workloads, Tests 1–7, 20-field result schema
│   ├── compatibility-matrix.md         # Cross-engine compatibility matrix, deep dives, & risk register
│   ├── installation.md                 # Step-by-step DigitalOcean (CLI) & local macOS setup guide
│   ├── digitalocean-deployment.md      # Step-by-step DigitalOcean Web Console + Terminal guide
│   └── execution-runbook.md            # Phase 6 live execution sequence & diagnostics
├── infrastructure/                     # Phase 2: Server provisioning, networking, & OS tuning
│   ├── ansible/
│   ├── networking/
│   └── server-config/
├── databases/                          # Phase 4: Independent single-candidate deployment configs
│   ├── pgedge/
│   ├── couchdb/
│   ├── cassandra/
│   ├── tidb/
│   └── mariadb-galera/
├── monitoring/                         # Phase 3: Prometheus, Grafana dashboards, & exporters
│   ├── prometheus/
│   ├── grafana/
│   └── exporters/
├── benchmarks/                         # Phase 5: Workload generators & partition/recovery suites
│   ├── read/
│   ├── write/
│   ├── replication/
│   ├── conflict/
│   ├── network-partition/
│   └── recovery/
├── scripts/                            # Orchestration wrappers (deploy.sh, benchmark.sh, collect-results.sh)
├── results/                            # Phase 6–7: Raw runs, aggregated stats, & comparison charts
│   ├── raw/
│   ├── processed/
│   └── charts/
└── reports/                            # Phase 7: Final 13-section academic research report
```

### Documentation & Report Links

- [Research Overview](docs/research-overview.md)
- [System & Network Architecture](docs/architecture.md)
- [Infrastructure & Pre-Flight Specification](docs/infrastructure.md)
- [Benchmarking Methodology](docs/methodology.md)
- [Compatibility Matrix & Risk Register](docs/compatibility-matrix.md)
- [Installation Guide (DigitalOcean & Local)](docs/installation.md)
- [DigitalOcean Step-by-Step Deployment Guide](docs/digitalocean-deployment.md)
- [Phase 6 Live Execution Runbook](docs/execution-runbook.md)
- [Final Research Report (13-Section Framework)](reports/final-research-report.md)

---

## Hardware Profiles

To balance academic reproducibility with the real-world resource floors of Java/Raft-based engines (Cassandra 5.0 and colocated TiDB 8.5 LTS), this laboratory defines two documented profiles on **Ubuntu Server 24.04 LTS**:

| Profile | Servers A, B, C (Edge DB Nodes) | Server D (Benchmark & Monitoring) | Notes |
| :--- | :--- | :--- | :--- |
| **Recommended Uniform Profile** | **4 vCPU, 8 GB RAM**, 80 GB SSD | **4 vCPU, 8 GB RAM**, 40 GB SSD | Prevents TiKV/RocksDB and Cassandra JVM OOMs; isolates monitoring from workload generation on Server D |
| **Initial / Low-Memory Fallback** | **2 vCPU, 4 GB RAM**, 80 GB SSD | **2 vCPU, 4 GB RAM**, 40 GB SSD | Requires strict TiKV `block-cache` (`512MB`) and TiDB `mem-quota-query` caps; Cassandra runs at absolute 4 GB sandbox minimum |

> **Deployment Rule:** Each of the five database technologies is deployed **independently** on the same 3-node cluster and cleanly wiped/reverted between candidates. Never co-install multiple database systems simultaneously.

---

## Execution Workflow & Status

- [x] **Phase 1 – Research and Architecture Validation** *(Directory scaffold, compatibility matrix, risk audit, validated topology, and methodology documentation complete)*
- [x] **Phase 2 – Infrastructure Preparation** *(Ansible host prep, private networking, `chrony` NTP, UFW firewall, `tc netem` WAN emulation, systemd slices, and clean-slate reset scripts ready in `infrastructure/`)*
- [x] **Phase 3 – Monitoring Setup** *(Prometheus, Pushgateway, alerts, Node/DB exporter configs, and 5 Grafana dashboard JSONs ready in `monitoring/`)*
- [x] **Phase 4 – Database Deployment** *(Independent Ansible/config deployments & verification scripts for pgEdge Spock, CouchDB, Cassandra, TiDB, MariaDB Galera ready in `databases/` & `scripts/deploy.sh`)*
- [x] **Phase 5 – Benchmark Implementation** *(Normalized Python adapters & Tests 1–7 runners, native wrappers, `partition.sh`, `benchmark.sh`, & `collect-results.sh` ready in `benchmarks/` & `scripts/`)*
- [ ] **Phase 6 – Experiment Execution** *(Runbook ready in `docs/execution-runbook.md`; awaiting live 4-server execution of Tests 1–7 × 3 runs)*
- [ ] **Phase 7 – Analysis and Reporting** *(Chart pipeline `scripts/generate_charts.py` & 13-section `reports/final-research-report.md` framework ready; awaiting Phase 6 data to populate Section 8)*
# distributed-db-benchmark
