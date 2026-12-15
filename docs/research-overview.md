# Research Overview

## 1. Project Background and Motivation

Modern edge computing architectures increasingly require databases that operate across geographically distributed branches or edge locations while maintaining low local read/write latency, resilience to intermittent WAN links, and deterministic convergence upon reconnection. **pgEdge (Spock)** addresses these requirements within the PostgreSQL ecosystem through asynchronous multi-master logical replication, conflict-free delta-apply columns, and commit-timestamp-based conflict resolution.

However, organizations evaluating edge data tiers often consider non-PostgreSQL open-source distributed databases that offer fundamentally different architectural tradeoffs—ranging from document-oriented offline-first synchronization to Dynamo-style tunable consistency, Raft-backed NewSQL, and virtually synchronous relational clustering.

**Primary Research Question:**
> *"Can open-source distributed database technologies provide comparable or better performance, reliability, data synchronization, and offline recovery capabilities than pgEdge for edge computing environments?"*

---

## 2. Technologies Under Evaluation

Every alternative is treated and deployed as an **independent distributed database system**, not as a PostgreSQL extension or compatibility wrapper.

| Role | System | Target Release | Architectural Paradigm | Official Reference |
| :--- | :--- | :--- | :--- | :--- |
| **Reference** | **pgEdge (Spock)** | PostgreSQL 17/18 + Spock 5.0 / 6.0 | Multi-master asynchronous logical WAL replication over PostgreSQL | [pgedge.com](https://www.pgedge.com/) · [github.com/pgEdge/spock](https://github.com/pgEdge/spock) |
| **Alternative 1** | **Apache CouchDB** | CouchDB 3.5.x (`3.5.4`) | Offline-first peer-to-peer MVCC JSON document store | [couchdb.apache.org](https://couchdb.apache.org/) |
| **Alternative 2** | **Apache Cassandra** | Cassandra 5.0.x (`5.0.9`) | Masterless ring wide-column store with tunable consistency | [cassandra.apache.org](https://cassandra.apache.org/) |
| **Alternative 3** | **TiDB** | TiDB v8.5 LTS (TiDB + PD + TiKV) | Decoupled SQL + Raft-replicated RocksDB KV NewSQL | [pingcap.com](https://www.pingcap.com/) |
| **Alternative 4** | **MariaDB Galera Cluster** | MariaDB 11.8 LTS + Galera 4 | Virtually synchronous multi-primary certification cluster | [mariadb.com](https://mariadb.com/) |

---

## 3. Core Evaluation Dimensions

Each technology is investigated theoretically (via official documentation and source repositories) and empirically (via controlled 3-node experiments) across eleven core dimensions:

1. **Distributed Database Architecture:** Node symmetry, coordinator/leader roles, storage engine design, and component decoupling.
2. **Multi-Node Replication:** Asynchronous WAL/change-feed shipping vs. quorum/Raft/virtually synchronous write-set replication.
3. **Multi-Master Write Capabilities:** Whether all three edge nodes accept concurrent local writes under normal and degraded conditions.
4. **Data Synchronization:** Replication latency, synchronization throughput, and checkpoint/slot retention behavior.
5. **Conflict Detection and Resolution:** Silent LWW overwrites vs. revision-tree preservation vs. commit-time abort/rollback vs. CRDT-like `delta_apply`.
6. **Offline Operation:** Availability of local reads and writes on an isolated edge node during network partitions.
7. **Network Partition Recovery:** Backlog catch-up mechanisms (WAL slot replay, `_replicator` checkpoints, hinted handoff + repair, Raft log/snapshot, IST vs. SST) and time to converge.
8. **Data Consistency:** Eventual, tunable per-query, causal/virtually synchronous, or strict serializable/snapshot isolation guarantees.
9. **Database Performance:** Single-node baseline, distributed non-overlapping throughput, and P50/P95/P99 latency.
10. **Resource Consumption:** CPU, RAM, disk I/O, and inter-node network overhead under constrained edge hardware.
11. **Scalability and Reliability:** Behavior across 1, 2, and 3 participating nodes, including failure modes and quorum constraints.

---

## 4. Research Integrity and Validity Rules

To ensure academic rigor and eliminate architectural bias:

- **No Forced Parity:** Quorum-based CP systems (TiDB, MariaDB Galera, and Cassandra at `QUORUM`) intentionally reject writes—and in Galera's case, reads—on minority partitions to prevent split-brain. These rejections are measured and documented as expected consistency enforcement, not misconfigured failures.
- **Independent Deployment:** Only one database candidate runs on the 3-node cluster at any time. Nodes are cleanly reset between candidates.
- **Identical Infrastructure:** Hardware, OS (`Ubuntu Server 24.04 LTS`), network topology, and time synchronization (`chrony`) are held constant across candidates wherever technically feasible; any engine-specific OS or memory-cap tuning is explicitly recorded.
- **Independent Observability:** Host and database telemetry are scraped out-of-band by Prometheus and isolated from the workload generator via dedicated cgroup slices on Server D.
- **Dual-Layer Workloads:** Cross-engine comparisons use a normalized logical schema (`edge_accounts`) executed by a common Python harness, supplemented by native tools (`pgbench`, `sysbench`, `cassandra-stress`) to verify engine ceilings.
- **Zero Fabricated Data:** All errors, OOM kills, certification aborts, timeouts, and unsupported scenarios are logged and reported honestly.

---

## 5. Deliverables and Seven-Phase Roadmap

### Research Deliverables
- **A. Technical Documentation (`docs/`):** Validated architecture, infrastructure specs, methodology, and compatibility matrix.
- **B. Implementation (`infrastructure/`, `databases/`, `monitoring/`, `benchmarks/`, `scripts/`):** Reproducible Ansible playbooks, database configs, Prometheus/Grafana stack, workload runners, and partition automation.
- **C. Research Results (`results/`):** Raw CSV/JSON logs (`≥ 3` runs per experiment), aggregated statistics (mean, standard deviation, CV%), and comparative charts.
- **D. Final Research Report (`reports/final-research-report.md`):** Structured into 13 academic sections from Abstract through References.

### Phase Progression

| Phase | Scope | Status |
| :--- | :--- | :--- |
| **Phase 1** | Research & architecture validation, compatibility matrix, risk audit, documentation | **Complete** |
| **Phase 2** | Server preparation, private network, `chrony` NTP, UFW security, reset scripts | Pending |
| **Phase 3** | Prometheus, Pushgateway, Grafana, Node Exporter, and DB exporter deployment | Pending |
| **Phase 4** | Independent deployment & verification of the 5 database candidates | Pending |
| **Phase 5** | Dataset seeding, Python harness, native wrappers, partition/recovery scripts | Pending |
| **Phase 6** | Controlled execution of Tests 1–7 (`× 3` repetitions) & PromQL snapshots | Pending |
| **Phase 7** | Statistical analysis, chart generation, and final 13-section research report | Pending |
