# Technology Compatibility Matrix and Risk Register

## 1. Comprehensive Compatibility Matrix

All technical claims below are verified against official project documentation and source repositories for **Ubuntu Server 24.04 LTS**.

| Evaluation Dimension | **pgEdge (Spock)** *(Reference)* | **Apache CouchDB** | **Apache Cassandra** | **TiDB (TiDB + PD + TiKV)** | **MariaDB Galera Cluster** |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Target Version** | PostgreSQL 16–18 + **Spock 5.0 / 6.0** | **CouchDB 3.5.x** (e.g., `3.5.4`) | **Cassandra 5.0.x** (e.g., `5.0.9`) | **TiDB v8.5 LTS** (via TiUP `v1.5+`) | **MariaDB 11.8 LTS** + `galera-4` |
| **Core OSS License** | **PostgreSQL License** (permissive OSS) | **Apache License 2.0** | **Apache License 2.0** | **Apache License 2.0** (TiDB, PD, TiKV) | **GPLv2** (MariaDB Server & Galera) |
| **Maintenance Status** | Actively maintained (`pgEdge/spock`) | Actively maintained (ASF 3.5.x line) | Actively maintained (ASF 5.0.x line) | Actively maintained (PingCAP v8.5 LTS) | Actively maintained (MariaDB 11.8 LTS; Codership acquired by MariaDB plc in 2025) |
| **Ubuntu 24.04 Install Path** | Compile patched PG + Spock from GitHub OSS source *(no cert needed)*; or pgEdge Enterprise APT *(requires `client.crt`)* | Official Apache CouchDB APT repo (bundles Erlang/OTP) | Official Apache Cassandra Debian repo + `openjdk-17-jdk` | `tiup cluster` deploying static binaries (`numactl`, `tar`, `sshpass`) | Official MariaDB `mariadb_repo_setup` (`mariadb-11.8` + `galera-4`) |
| **Official Architecture** | Multi-master PostgreSQL nodes with logical decoding extension | Distributed Erlang/HTTP JSON document store (deployed as 3 standalone edge nodes for `_replicator` sync) | Masterless peer-to-peer Dynamo ring with consistent hashing | Decoupled stateless SQL (`TiDB`), metadata/TSO (`PD`), & RocksDB KV (`TiKV`) | Symmetric multi-primary InnoDB nodes using Galera `wsrep` library |
| **Replication Mechanism** | Asynchronous WAL logical decoding + replication slots | Asynchronous MVCC `_changes` feed via `_replicator` DB | Peer-to-peer tunable replication + hinted handoff + Merkle-tree anti-entropy repair | Synchronous **Raft** consensus per TiKV Region + 2PC distributed transactions | **Virtually synchronous** write-set broadcasting & optimistic certification |
| **Supported Consistency Models** | Eventual consistency across nodes; local node ACID | Eventual consistency (per-document MVCC revisions) | Tunable per query (`ONE`, `LOCAL_ONE`, `QUORUM`, `LOCAL_QUORUM`, `ALL`); Paxos LWT | Strong consistency (External consistency / Snapshot Isolation) | Strong / causal (virtually synchronous; strict reads via `wsrep_sync_wait`) |
| **Multi-Node Write Support** | Yes (active-active on all 3 nodes) | Yes (active-active on all 3 nodes) | Yes (any node acts as write coordinator) | Yes (any TiDB node accepts writes; TiKV Raft leaders serialize) | Yes (all 3 nodes accept writes concurrently) |
| **Conflict Detection & Resolution** | Configurable `spock.conflict_resolution` (default `last_update_wins` via `track_commit_timestamp`), plus `delta_apply` CRDT-style numeric counters; `spock.exception_log` | Preserves **all** divergent branches in `_conflicts` array; deterministic winner selected for reads; app merges & deletes losing `_rev`s | Silent **Last-Write-Wins (LWW)** per cell using microsecond timestamps (clock-skew sensitive) | **Prevented/aborted:** pessimistic locking (default) or optimistic 2PC conflict error (`Error 9007`); zero silent divergence | **Optimistic certification rollback:** conflicting write fails certification (`wsrep_local_cert_failures`) with SQL `Error 1213` |
| **Offline Capabilities (Isolated Node C)** | **Full local reads & writes**; WAL buffered in provider slots (`max_slot_wal_keep_size` limit) | **Full local reads & writes** natively; built for offline-first sync | **At `CL=ONE`:** local reads & writes succeed. **At `CL=QUORUM`:** rejects reads & writes | **No offline writes.** Majority `A+B` stays up; isolated `C` cannot reach Raft quorum | **No offline writes or reads.** Isolated `C` enters `Non-Primary` state and rejects queries |
| **Network Recovery Mechanism** | Incremental WAL replay from replication slots (full resync if slot invalidated) | Incremental checkpointed `_replicator` catch-up | Hinted handoff replay (within `max_hint_window_ms`, default 3h) + `nodetool repair` | Fast Raft log catch-up, or Raft snapshot if log compacted | **IST** (fast, if missed write-sets remain in `gcache`) or **SST** (full `mariabackup` copy) |
| **Supported 3-Node Edge Deployment** | 3 PG nodes, 6 bidirectional Spock subscriptions | 3 standalone CouchDB nodes, 6 continuous `_replicator` docs | 3-node cluster, `RF=3` | 3 colocated nodes (each hosting TiDB + PD + TiKV, `max-replicas=3`) | 3-node Galera cluster (`gcomm://A,B,C`) |
| **Minimum Resource Reality** | Moderate: runs cleanly on `2 vCPU / 4 GB` (`8 GB` preferred) | Lightweight: runs cleanly on `2 vCPU / 4 GB` | Heavy JVM: `4 GB` is absolute sandbox minimum; **`8 GB+` recommended** | Heavy 3-daemon stack: `8–16 GB` recommended; `4 GB` requires strict RocksDB/TiDB caps | Moderate: runs cleanly on `2 vCPU / 4 GB` (`8 GB` preferred) |
| **Prometheus Observability** | `postgres_exporter` (`:9187`) + `spock.node_status` / `subscription_status` / `subscription_stats` | **Native** `/_prometheus` on `:17986` (`additional_port = true`) | **JMX Exporter Java Agent** (`:7070` in `cassandra-env.sh`) | **Native** `/metrics` on `:10080` (TiDB), `:2379` (PD), `:20180` (TiKV) | `mysqld_exporter` (`:9104`) exposing InnoDB + `wsrep_*` variables |

---

## 2. Technology Deep-Dive Notes & Subtle Limitations

### 2.1 pgEdge (Spock)
- **PostgreSQL Core Patches Required:** Spock is not a pure standalone extension for unmodified upstream PostgreSQL; compiling Spock from source requires applying version-specific patches (`spock/patches/<pg_version>/*.diff`) to the PostgreSQL server source tree.
- **Enterprise Repo vs. OSS Source Build:** `downloads.pgedge.com` APT packages require registering the host (`pgedge-subscription-manager`) and installing a signed `client.crt`. To keep the laboratory 100% reproducible without commercial gates, our default Phase 4 deployment compiles patched PostgreSQL + Spock from official GitHub source, while supporting the APT package flow if an evaluation cert is provided.
- **Offline Slot Risk:** If Node C remains partitioned long enough for WAL accumulation to fill disk or exceed `max_slot_wal_keep_size`, PostgreSQL invalidates the slot and requires a manual full resync.

### 2.2 Apache CouchDB
- **Standalone Mesh vs. Erlang Cluster:** CouchDB's native 3-node Erlang cluster mode distributes shards across nodes and does not represent autonomous offline edge replicas. Edge deployments use **three independent CouchDB instances** connected via continuous `_replicator` jobs.
- **No Inline Merge During Sync:** CouchDB never runs merge scripts during replication. Conflicting writes create sibling revisions in `_conflicts` across all replicas deterministically; applications must periodically read `_conflicts`, merge, and write `_deleted: true` on losing revisions.

### 2.3 Apache Cassandra
- **Clock Skew Sensitivity:** Because LWW resolves conflicts purely on timestamps, clock drift between nodes directly causes silent out-of-order overwrites. `chrony` enforcement (`< 2 ms`) is mandatory.
- **Tombstones & Hint Windows:** Deletes create tombstones rather than immediate removals, and hints are only buffered up to `max_hint_window_ms` (default 3 hours). Longer outages require `nodetool repair`.

### 2.4 TiDB
- **Multi-Daemon Resource Footprint:** Colocating TiDB, PD, and TiKV on small edge VMs creates intense CPU, memory, and fsync competition. On `4 GB` RAM, strict memory limits are required to avoid OOM kills; **`8 GB` RAM** is the recommended uniform baseline.
- **Strong Consistency Tradeoff:** Raft consensus guarantees zero split-brain and linearizable ACID semantics, but an isolated minority node cannot accept writes—making TiDB fundamentally unsuitable for disconnected edge writes.

### 2.5 MariaDB Galera Cluster
- **Flow Control Throttling:** Galera paces the entire cluster to the slowest applying node (`wsrep_flow_control_paused`), which can amplify latency spikes under asymmetric edge hardware or WAN links.
- **`gcache` Sizing (`IST` vs. `SST`):** If `gcache.size` overflows during a partition (Test 5), reconnecting Node C triggers a full `mariabackup` SST rather than a fast IST, dramatically increasing recovery time (Test 6) and donor disk/network load.

---

## 3. Technical Risk, Missing Component, and Assumption Register

| Risk ID | Severity | Affected Systems | Issue / Unsupported Assumption | Mitigation Implemented in This Lab |
| :--- | :--- | :--- | :--- | :--- |
| **R-01** | **High** | TiDB, Cassandra | `2 vCPU / 4 GB RAM` starves colocated TiDB/PD/TiKV and pushes Cassandra to its OOM floor | Define `4 vCPU / 8 GB RAM` as Recommended Uniform Profile; document explicit memory caps if `4 GB` fallback is used |
| **R-02** | **High** | pgEdge (Spock) | pgEdge APT repo requires subscription cert (`client.crt`), and Spock needs patched PG core | Default to automated OSS source build from `pgEdge/spock` + patched PG source |
| **R-03** | **High** | CouchDB | Deploying CouchDB in 3-node Erlang cluster mode breaks autonomous offline-first edge semantics | Deploy 3 standalone CouchDB nodes linked by 6 continuous `_replicator` jobs |
| **R-04** | **Medium** | Server D | Co-locating load generators and Prometheus/Grafana on 2 vCPU / 4 GB causes monitoring scrape gaps | Upgrade Server D to `4 vCPU / 8 GB` and enforce `monitoring.slice` vs `benchmark.slice` cgroups |
| **R-05** | **Medium** | All 5 DBs | `pgbench` alone cannot benchmark CouchDB, Cassandra, TiDB, and MariaDB fairly | Dual-layer suite: unified Python harness (`edge_accounts`) + native engine tools |
| **R-06** | **Medium** | All 5 DBs | Naive network disconnect on Node C breaks SSH and Prometheus scraping from Server D | Peer-scoped `iptables` partition drops only Node C ↔ Nodes A/B traffic while keeping Server D connectivity |
| **R-07** | **Medium** | pgEdge, Cassandra | Clock drift invalidates LWW conflict resolution and cross-node replication lag measurements | Enforce `chrony` NTP sync across all 4 servers with automated `< 2 ms` pre-flight check |
| **R-08** | **Low** | TiDB, Galera | 2-node mode in Test 7 lacks quorum fault tolerance (`majority of 2 = 2`) | Document quorum semantics explicitly; use Test 7 to measure 1→2→3 node scaling overhead only |

---

## 4. Official Documentation References

- **pgEdge Platform & Enterprise Docs:** [https://www.pgedge.com/](https://www.pgedge.com/)
- **pgEdge Spock Repository & Patches:** [https://github.com/pgEdge/spock](https://github.com/pgEdge/spock)
- **Apache CouchDB Documentation (3.5.x, Replication, Conflicts, Prometheus):** [https://couchdb.apache.org/](https://couchdb.apache.org/)
- **Apache Cassandra Documentation (5.0.x, Consistency, Hinted Handoff, Hardware):** [https://cassandra.apache.org/](https://cassandra.apache.org/)
- **PingCAP / TiDB Documentation (v8.5 LTS, TiUP Deployment, Metrics, Memory Tuning):** [https://www.pingcap.com/](https://www.pingcap.com/)
- **MariaDB & Galera Cluster Documentation (11.8 LTS, `wsrep`, IST/SST):** [https://mariadb.com/](https://mariadb.com/)
