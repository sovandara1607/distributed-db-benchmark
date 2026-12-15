# Comparative Evaluation of pgEdge (Spock) and Open-Source Non-PostgreSQL Distributed Databases for Edge Computing

> **Status Notice:** This report provides the complete academic architecture, methodology, verified comparative analysis, and structured empirical results framework. Quantitative benchmark fields in **Section 8** are explicitly marked **`[Pending live 4-server execution]`** and will be populated directly from `results/processed/report_tables.md` and `results/charts/` once Phase 6 runs complete on provisioned Ubuntu Server 24.04 LTS hosts. No benchmark metrics have been fabricated.

---

## 1. Abstract

Edge computing workloads increasingly demand geo-distributed data persistence that tolerates intermittent wide-area connectivity, sustains low-latency local reads and writes, and converges deterministically after network partitions. **pgEdge (Spock)** brings multi-master logical replication and conflict-free delta-apply semantics to PostgreSQL, raising a central architectural question: *can open-source distributed database technologies that are not based on PostgreSQL provide comparable or superior performance, reliability, data synchronization, and offline recovery capabilities for edge computing environments?*

This research evaluates **pgEdge (Spock)** as the reference technology alongside four independent non-PostgreSQL open-source systems: **Apache CouchDB 3.5**, **Apache Cassandra 5.0**, **TiDB v8.5 LTS**, and **MariaDB Galera Cluster 11.8 LTS**. We design and implement a reproducible four-server Ubuntu 24.04 LTS laboratory comprising three edge database nodes and one isolated benchmark and monitoring server running Prometheus, Pushgateway, and Grafana. Using a dual-layer benchmarking methodology (a normalized Python workload harness over an identical `edge_accounts` domain entity supplemented by native tools), we define seven controlled experiments spanning single-node baselines, unidirectional replication lag, distributed non-overlapping writes, hot-key conflict resolution, peer-scoped network partition isolation, post-partition recovery, and 1-to-3 node scalability. Architectural validation confirms a fundamental divide between asynchronous AP/offline-first systems (pgEdge Spock, CouchDB, and Cassandra at `LOCAL_ONE`) and consensus/certification CP systems (TiDB, MariaDB Galera, and Cassandra at `LOCAL_QUORUM`), demonstrating that no single alternative offers a drop-in substitute for pgEdge without explicit tradeoffs in offline availability, conflict semantics, or hardware footprint.

---

## 2. Introduction

Traditional centralized relational databases struggle at the network edge due to round-trip WAN latency, single-region failure domains, and inability to accept writes during backhaul disconnects. PostgreSQL-at-the-Edge solutions such as pgEdge address these challenges by pairing standard PostgreSQL semantics with Spock asynchronous multi-master logical replication. Yet engineering teams building edge platforms frequently weigh non-PostgreSQL distributed databases—document stores, wide-column Dynamo rings, NewSQL Raft clusters, and synchronous multi-primary SQL clusters—hoping for simpler operations, higher write throughput, or stronger consistency.

Evaluating these candidates requires strict methodological discipline. Different database engines expose incompatible protocols (PostgreSQL SQL, HTTP/JSON REST, CQL, MySQL SQL), enforce incompatible consistency guarantees (eventual vs. linearizable), and demand vastly different memory floors. Treating them naively with a single SQL benchmark such as `pgbench` or expecting Raft-based clusters to accept disconnected writes produces misleading conclusions. This study constructs a controlled, reproducible testbed that preserves architectural honesty while enabling fair quantitative comparison.

---

## 3. Research Background

The primary research objective is to investigate whether independent non-PostgreSQL open-source distributed databases can match or exceed pgEdge across eleven operational dimensions:

1. Distributed database architecture
2. Multi-node replication mechanics
3. Multi-master write capabilities
4. Data synchronization latency and throughput
5. Conflict detection and resolution behavior
6. Offline operation under network isolation
7. Network partition recovery speed and consistency
8. Supported consistency models
9. Baseline and distributed read/write performance
10. Resource consumption (CPU, RAM, disk, network) on constrained edge hardware
11. Scalability and reliability from one to three nodes

**Primary Research Question:**
> *"Can open-source distributed database technologies provide comparable or better performance, reliability, data synchronization, and offline recovery capabilities than pgEdge for edge computing environments?"*

---

## 4. Related Technologies

All specifications below are verified from official project documentation and source repositories for **Ubuntu Server 24.04 LTS**:

### 4.1 pgEdge (Spock) — Reference Technology
- **Architecture & Licensing:** Patched PostgreSQL (15–19; `17.2` in this study) with the open-source `pgEdge/spock` extension (Spock 5.0/6.0) under the permissive **PostgreSQL License**. Deployed either via open-source GitHub source compilation (applying `spock/patches/17/*.diff`) or pgEdge Enterprise APT repositories (requiring a subscription/evaluation certificate).
- **Replication & Consistency:** Asynchronous multi-master logical replication decoding PostgreSQL WAL streams via replication slots. Nodes provide local ACID transactions and cluster-wide eventual consistency.
- **Conflict Resolution & Offline Behavior:** Supports configurable `spock.conflict_resolution` (default `last_update_wins` requiring `track_commit_timestamp = on`), CRDT-like `delta_apply` columns (`log_old_value = true`) for numeric counters, and `spock.exception_log` auditing. Isolated nodes continue serving local reads and writes while provider nodes retain WAL in replication slots (bounded by `max_slot_wal_keep_size` and disk space).

### 4.2 Apache CouchDB (`3.5.x`)
- **Architecture & Licensing:** Document-oriented JSON store written in Erlang/OTP under the **Apache License 2.0**. For edge computing, CouchDB is deployed as **three independent single-node instances** (`single_node = true`) linked by continuous bidirectional `_replicator` documents, rather than a sharded Erlang cluster.
- **Replication & Consistency:** Asynchronous peer-to-peer MVCC replication over HTTP/REST (`_changes` feed) with eventual consistency.
- **Conflict Resolution & Offline Behavior:** Built natively for offline-first synchronization. Concurrent updates create divergent revision branches; CouchDB deterministically picks one winning revision for reads while preserving losing branches in `_conflicts` until application logic merges them and marks losing `_rev` tokens `"_deleted": true`.

### 4.3 Apache Cassandra (`5.0.x`)
- **Architecture & Licensing:** Masterless peer-to-peer Dynamo-style wide-column store running on OpenJDK 17 under the **Apache License 2.0**, configured with `Replication Factor = 3` (`NetworkTopologyStrategy`).
- **Replication & Consistency:** Tunable per-query consistency (`LOCAL_ONE`, `LOCAL_QUORUM`, `ALL`) plus Paxos/LWT support. Strong consistency holds when `R + W > RF`.
- **Conflict Resolution & Offline Behavior:** Cell-level **Last-Write-Wins (LWW)** based on microsecond timestamps (highly sensitive to NTP clock skew). During a partition, `LOCAL_ONE` permits isolated reads and writes while `LOCAL_QUORUM` rejects them (`UnavailableException`). Coordinators buffer missed writes as hints up to `max_hint_window` (default 3 hours); longer outages require `nodetool repair`.

### 4.4 TiDB (`v8.5 LTS`)
- **Architecture & Licensing:** Distributed NewSQL database under the **Apache License 2.0**, composed of stateless SQL servers (`TiDB`), Placement Driver (`PD`), and RocksDB-backed Raft storage (`TiKV`), deployed via TiUP.
- **Replication & Consistency:** Synchronous **Raft** consensus across TiKV Regions and distributed 2PC transactions providing strong consistency (External / Snapshot Isolation).
- **Conflict Resolution & Offline Behavior:** Pessimistic locking (default) or optimistic 2PC aborts conflicting transactions (`Error 9007`). Majority partitions (`2/3`) remain operational; isolated minority nodes cannot reach Raft quorum and reject writes and linearizable reads. Colocating TiDB + PD + TiKV imposes a heavy RAM footprint requiring explicit RocksDB `block-cache` and `mem-quota-query` caps on small edge nodes.

### 4.5 MariaDB Galera Cluster (`11.8 LTS`)
- **Architecture & Licensing:** Multi-primary InnoDB cluster integrating `galera-4` (`libgalera_smm.so`) under **GPLv2** (with Codership acquired by MariaDB plc in 2025).
- **Replication & Consistency:** **Virtually synchronous** write-set replication (`wsrep`) across all cluster members with optimistic certification at commit.
- **Conflict Resolution & Offline Behavior:** Conflicting concurrent row updates fail `wsrep` certification (`wsrep_local_cert_failures`) and roll back with SQL `Error 1213`. Under partition, the 2/3 majority remains `Primary`, while the isolated node transitions to `Non-Primary` and rejects both reads and writes (`Error 1047`). Recovery uses fast Incremental State Transfer (**IST**) if missed write-sets fit in `gcache`, falling back to full `mariabackup` State Snapshot Transfer (**SST**) otherwise.

---

## 5. System Architecture

The testbed consists of three symmetric edge database nodes (`node-a`, `node-b`, `node-c`) and one isolated benchmark and monitoring host (`bench-mon`), communicating over a private `10.10.0.0/24` subnet with zero public exposure of database or exporter ports.

```mermaid
flowchart LR
    subgraph ServerD["Server D: bench-mon (10.10.0.14)"]
        Bench["benchmark.slice\nPython Harness & Native Tools"]
        Push["Pushgateway (:9091)"]
        Prom["Prometheus (:9090)"]
        Graf["Grafana (:3000)"]
        Bench --> Push --> Prom --> Graf
    end

    subgraph Cluster["Private Subnet 10.10.0.0/24"]
        A["Node A (10.10.0.11)\nActive DB + Exporters"]
        B["Node B (10.10.0.12)\nActive DB + Exporters"]
        C["Node C (10.10.0.13)\nActive DB + Exporters"]
        A <--> B
        B <-->|"Blocked in Test 5"| C
        A <-->|"Blocked in Test 5"| C
    end

    Bench --> A & B & C
    A & B & C -.->|"5s Scrapes (Preserved in Test 5)"| Prom
```

Key architectural safeguards:
- **Monitoring Independence:** Server D isolates `monitoring.slice` (Prometheus, Pushgateway, Grafana) from `benchmark.slice` (workload runners) via systemd cgroups.
- **Scoped Partition Isolation:** `benchmarks/network-partition/partition.sh` uses a custom `EDGE_PARTITION` `iptables` chain and `conntrack` state flushing to drop traffic *exclusively* between `node-c` and `{node-a, node-b}`, keeping `bench-mon` (`10.10.0.14`) SSH, test traffic, and Prometheus scraping active on Node C during Test 5.
- **Time Synchronization:** All four servers run `chrony` with an automated pre-flight gate enforcing `< 2.0 ms` clock skew (`chronyc tracking`), preventing false LWW inversions and lag measurement errors.

---

## 6. Experimental Environment

| Host | Role | Private IP | Recommended Uniform Profile | Initial / Fallback Profile | OS & Storage |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Server A (`node-a`)** | Edge DB Node A | `10.10.0.11` | **4 vCPU, 8 GB RAM** | 2 vCPU, 4 GB RAM | 80 GB SSD, Ubuntu 24.04 LTS |
| **Server B (`node-b`)** | Edge DB Node B | `10.10.0.12` | **4 vCPU, 8 GB RAM** | 2 vCPU, 4 GB RAM | 80 GB SSD, Ubuntu 24.04 LTS |
| **Server C (`node-c`)** | Edge DB Node C | `10.10.0.13` | **4 vCPU, 8 GB RAM** | 2 vCPU, 4 GB RAM | 80 GB SSD, Ubuntu 24.04 LTS |
| **Server D (`bench-mon`)** | Benchmark & Monitoring | `10.10.0.14` | **4 vCPU, 8 GB RAM** | 2 vCPU, 4 GB RAM | 40 GB SSD, Ubuntu 24.04 LTS |

Between every candidate deployment, `infrastructure/ansible/reset-nodes.yml` (or a clean VM snapshot revert) removes all database packages, data directories, `iptables` chains, and `tc netem` shapers, and verifies clean baseline host health. Observability runs via `node_exporter` (`:9100`), `postgres_exporter` (`:9187`), CouchDB `/_prometheus` (`:17986`), Cassandra JMX Exporter (`:7070`), TiDB/PD/TiKV native `/metrics` (`:10080`, `:2379`, `:20180`), and `mysqld_exporter` (`:9104`).

---

## 7. Research Methodology

- **Normalized Dataset (`edge_accounts`):** `100,000` deterministically seeded records (`account_id`, `branch_id ∈ {1,2,3}`, `balance`, `version`, 256-byte `payload`, `updated_at`, `origin_node`) implemented natively in each engine (`benchmarks/common/seed.py`).
- **Dual-Layer Execution:** Primary cross-engine comparisons run through the unified Python harness (`benchmarks/`), supplemented by `pgbench`, `sysbench`, and `cassandra-stress` (`benchmarks/read/native_wrappers.sh`).
- **Seven Controlled Experiments (× 3 Repetitions Each):**
  - **Test 1 (Baseline):** 1-node read, write, and mixed (`70R/30W`) with replication disabled.
  - **Test 2 (Replication):** Marker inserts on `node-a` polled on `node-b` and `node-c` for lag and sync throughput.
  - **Test 3 (Distributed Writes):** Concurrent non-overlapping branch writes across all 3 nodes.
  - **Test 4 (Conflict Resolution):** Barrier-synchronized concurrent mutations on 100 shared hot keys across all 3 nodes (plus `--delta-apply` on pgEdge `edge_counters`).
  - **Test 5 (Network Partition):** 120s workload with `node-c` isolated from `node-a`/`node-b` (Cassandra evaluated at both `LOCAL_QUORUM` and `LOCAL_ONE`).
  - **Test 6 (Recovery):** Partition healed; measure time to full convergence, backlog drained, sync throughput, and cross-node SHA-256 hash consistency.
  - **Test 7 (Scalability):** Mixed workload across 1, 2, and 3 participating nodes (explicitly noting 2-node lack of fault tolerance for TiDB and Galera quorum systems).
- **20-Field Telemetry Schema:** Every run records all 20 metadata, performance, resource, and consistency fields (`results/raw/*.json`), aggregated into Mean, Standard Deviation, and CV% (`scripts/collect-results.sh`).

---

## 8. Benchmark Results

> **Execution Status:** `[Pending live 4-server execution]`. Once Phase 6 runs complete on the four Ubuntu 24.04 LTS servers, execute `./scripts/collect-results.sh` and `python3 scripts/generate_charts.py`, then insert `results/processed/report_tables.md` below.

### 8.1 Test 1: Single-Node Baseline (Mixed 70R/30W)

| Technology | Runs | Read TPS | Write TPS | Avg Latency (ms) | P95 Latency (ms) | CPU (%) | RAM (MB) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| pgEdge (Spock) | 0 | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| Apache CouchDB 3.5 | 0 | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| Apache Cassandra 5.0 | 0 | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| TiDB 8.5 LTS | 0 | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| MariaDB Galera 11.8 | 0 | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |

### 8.2 Test 2: Replication Propagation & Test 3: Distributed Non-Overlapping Writes

| Technology | Test 2 Repl. Delay (ms) | Test 2 Sync Throughput (rec/s) | Test 3 Agg. Write TPS | Test 3 P95 Latency (ms) | Test 3 Errors |
| :--- | :---: | :---: | :---: | :---: | :---: |
| pgEdge (Spock) | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| Apache CouchDB 3.5 | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| Apache Cassandra 5.0 | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| TiDB 8.5 LTS | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| MariaDB Galera 11.8 | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |

### 8.3 Tests 4, 5 & 6: Conflict Resolution, Partition Behavior & Recovery

| Technology | Test 4 Behavior & Consistency | Test 5 Isolated Writes (`node-c`) | Test 5 Isolated Reads (`node-c`) | Test 6 Recovery Time (s) | Test 6 Final Consistency |
| :--- | :--- | :---: | :---: | :---: | :---: |
| pgEdge (Spock) | LWW (`delta_apply` optional) — `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| Apache CouchDB 3.5 | `_conflicts` + App LWW — `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| Apache Cassandra 5.0 (`LOCAL_QUORUM`) | Cell LWW — `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| Apache Cassandra 5.0 (`LOCAL_ONE`) | Cell LWW — `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| TiDB 8.5 LTS | 2PC Abort (`Err 9007`) — `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |
| MariaDB Galera 11.8 | `wsrep` Rollback (`Err 1213`) — `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` | `[Pending]` |

### 8.4 Generated Comparison Charts (`results/charts/`)

Once `python3 scripts/generate_charts.py` runs against live data, the six comparison figures render at:
- `../results/charts/01_write_throughput.png`
- `../results/charts/02_read_throughput.png`
- `../results/charts/03_replication_latency.png`
- `../results/charts/04_resource_consumption.png`
- `../results/charts/05_recovery_time.png`
- `../results/charts/06_scalability_1_2_3_nodes.png`

---

## 9. Comparative Analysis

### 9.1 Verified Architectural Capabilities Matrix

| Capability | pgEdge (Spock) | Apache CouchDB 3.5 | Apache Cassandra 5.0 | TiDB 8.5 LTS | MariaDB Galera 11.8 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **PostgreSQL SQL & ACID Locally** | Yes | No (HTTP JSON) | No (CQL) | Partial (MySQL SQL, Distributed ACID) | Yes (MySQL SQL, InnoDB) |
| **Multi-Master Active-Active Writes** | Yes (Async) | Yes (Async) | Yes (Tunable) | Yes (Raft Leader per Region) | Yes (Virtually Sync) |
| **Conflict-Free Numeric Counters** | Yes (`delta_apply`) | Via App CRDT/Merge | Counters / LWW only | Prevented by Locks | Prevented by Certification |
| **Preserves Conflicting Revisions** | Logged in `exception_log` | **Yes (`_conflicts` tree)** | No (Silent LWW) | No (Aborted) | No (Aborted) |
| **Disconnected Edge Writes (`node-c`)** | **Yes** | **Yes** | **`LOCAL_ONE`: Yes** / `QUORUM`: No | **No** (Requires Raft Quorum) | **No** (Drops to `Non-Primary`) |
| **Disconnected Edge Reads (`node-c`)** | **Yes** | **Yes** | **`LOCAL_ONE`: Yes** / `QUORUM`: No | Stale/Unavailable | **No** (`Non-Primary` rejects) |
| **Edge Footprint (`2 vCPU / 4 GB`)** | Good | Excellent | Marginal (JVM Floor) | Risky (OOM without strict caps) | Good |

### 9.2 Empirical Performance & Overhead Synthesis

`[Pending live Phase 6 execution — synthesize throughput, P95/P99 latency, WAN sensitivity under tc netem, and resource efficiency per GB RAM from aggregated_stats.csv.]`

---

## 10. Discussion

From an architectural standpoint, the five evaluated technologies partition cleanly into two operational classes for edge computing:

1. **Offline-Capable AP / Asynchronous Edge Systems (pgEdge Spock, CouchDB, Cassandra `LOCAL_ONE`):**
   Only **pgEdge (Spock)**, **Apache CouchDB**, and **Apache Cassandra (`LOCAL_ONE`)** sustain local writes when an edge branch disconnects from the wider cluster. CouchDB is the strongest alternative to pgEdge for document-centric offline-first workflows because it retains every conflicting revision branch natively rather than silently discarding writes. However, CouchDB forfeits relational schemas, SQL joins, and transactional invariants. Cassandra provides high write resilience and tunable consistency, but its reliance on silent microsecond LWW (without LWT) and heavy JVM memory footprint makes it less suited to constrained relational edge nodes.
2. **Quorum / Consensus CP Systems (TiDB, MariaDB Galera, Cassandra `LOCAL_QUORUM`):**
   **TiDB** and **MariaDB Galera** solve a fundamentally different problem: preventing split-brain divergence across well-connected nodes. When `node-c` is partitioned, both systems intentionally sacrifice availability on the isolated node (`Non-Primary` in Galera, Raft minority in TiDB). Consequently, neither can replace pgEdge in disconnected edge deployments unless applications can tolerate complete write (and in Galera, read) outages during backhaul disconnects. Furthermore, colocated TiDB demands substantially higher RAM and CPU budgets than pgEdge or MariaDB Galera.

*(Empirical throughput, replication lag, and recovery duration tradeoffs will be integrated here upon Phase 6 completion.)*

---

## 11. Limitations

1. **Hardware Floor Constraints:** On `2 vCPU / 4 GB RAM`, colocated TiDB + PD + TiKV and Cassandra 5.0 operate near or below official minimums; `4 vCPU / 8 GB RAM` is required for fair, OOM-free uniform comparison.
2. **pgEdge OSS Source Build vs. Enterprise Packages:** Pre-built `pgedge-enterprise-postgres` APT packages require a subscription/evaluation certificate; this repository builds patched PostgreSQL 17 + Spock from official GitHub source for zero-gate academic reproducibility.
3. **Heterogeneous API & Transaction Normalization:** While the Python harness normalizes `edge_accounts` operations, Cassandra lacks multi-row ACID transactions and CouchDB uses HTTP/MVCC document revisions rather than SQL row locks.
4. **Two-Node Quorum Semantics in Test 7:** Two-node TiDB and two-node Galera configurations lack fault tolerance (`majority(2) = 2`) and are evaluated strictly for scaling overhead.
5. **Private LAN vs. Real Edge WANs:** Unthrottled 1 Gbps private LAN links mask cross-region latency penalties that heavily affect synchronous engines (TiDB, Galera); researchers should run Stage C (`wan-emulation.sh`) to capture realistic edge WAN behavior.

---

## 12. Conclusion

**Verified Architectural Conclusion:** No single non-PostgreSQL open-source database replicates pgEdge (Spock)'s exact combination of **PostgreSQL relational SQL compatibility, asynchronous multi-master writes, disconnected edge availability, and CRDT-like `delta_apply` conflict resolution** on modest edge hardware. **Apache CouchDB 3.5** is the closest functional counterpart for offline-first synchronization and lossless conflict auditing (`_conflicts`), at the cost of abandoning SQL and relational constraints. **Apache Cassandra 5.0** offers tunable availability (`LOCAL_ONE` vs. `LOCAL_QUORUM`) with higher RAM overhead and silent LWW tradeoffs, whereas **TiDB v8.5 LTS** and **MariaDB Galera 11.8 LTS** prioritize strong or virtually synchronous consistency and therefore reject isolated edge writes by design.

**Empirical Performance Conclusion:** `[Pending live 4-server execution of Phase 6 benchmark runs across all five candidates.]`

---

## 13. References

1. pgEdge Platform & Spock Documentation. Available at: [https://www.pgedge.com/](https://www.pgedge.com/)
2. pgEdge Spock GitHub Repository & PostgreSQL Patches. Available at: [https://github.com/pgEdge/spock](https://github.com/pgEdge/spock)
3. Apache CouchDB Official Documentation (3.5.x, Replication, Conflicts, Prometheus Endpoint). Available at: [https://couchdb.apache.org/](https://couchdb.apache.org/)
4. Apache Cassandra Official Documentation (5.0.x, Architecture, Consistency, Hinted Handoff). Available at: [https://cassandra.apache.org/](https://cassandra.apache.org/)
5. PingCAP TiDB Documentation (v8.5 LTS, TiUP Deployment, TiKV/TiDB Memory Tuning, Prometheus Metrics). Available at: [https://www.pingcap.com/](https://www.pingcap.com/)
6. MariaDB Foundation & Galera Cluster Documentation (11.8 LTS, `wsrep` Status & Certification, IST/SST). Available at: [https://mariadb.com/](https://mariadb.com/)
