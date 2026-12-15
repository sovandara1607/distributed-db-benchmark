# System and Network Architecture

## 1. High-Level Four-Server Topology

The laboratory consists of **three symmetric edge database nodes** (Servers A, B, C) and **one dedicated benchmark and monitoring server** (Server D), all running **Ubuntu Server 24.04 LTS** on a private subnet.

```mermaid
flowchart LR
    subgraph ServerD["Server D: bench-mon (10.10.0.14)"]
        direction TB
        Bench["Benchmark Slice\nPython Harness / pgbench /\nsysbench / cassandra-stress"]
        Push["Pushgateway (:9091)"]
        Prom["Prometheus (:9090)"]
        Graf["Grafana (:3000)"]
        Bench -->|"Push run metrics"| Push
        Push --> Prom
        Prom --> Graf
    end

    subgraph EdgeCluster["Private Network: 10.10.0.0/24 (1 Gbps LAN / optional tc netem WAN)"]
        NodeA["Server A: node-a (10.10.0.11)\nActive DB Candidate\nNode Exporter :9100 | DB Exporter"]
        NodeB["Server B: node-b (10.10.0.12)\nActive DB Candidate\nNode Exporter :9100 | DB Exporter"]
        NodeC["Server C: node-c (10.10.0.13)\nActive DB Candidate\nNode Exporter :9100 | DB Exporter"]
        NodeA <-->|"Sync / Replication"| NodeB
        NodeB <-->|"Peer cut in Test 5"| NodeC
        NodeA <-->|"Peer cut in Test 5"| NodeC
    end

    Bench -->|"Workloads (DB ports)"| NodeA
    Bench -->|"Workloads (DB ports)"| NodeB
    Bench -->|"Workloads (Preserved in Test 5)"| NodeC
    NodeA -.->|"Scrape :9100 + DB"| Prom
    NodeB -.->|"Scrape :9100 + DB"| Prom
    NodeC -.->|"Scrape :9100 + DB (Preserved)"| Prom
```

### ASCII Reference Layout

```text
                       ┌────────────────────────────────────────────────┐
                       │      Server D: bench-mon (10.10.0.14)          │
                       │  [benchmark.slice]      [monitoring.slice]     │
                       │  • Python Harness       • Prometheus (:9090)   │
                       │  • Native Tools         • Pushgateway (:9091)  │
                       │                         • Grafana (:3000)      │
                       └───────────┬───────────────────────▲────────────┘
                                   │ Workload Traffic      │ Metric Scrapes
                                   │ (10.10.0.0/24)        │ (Preserved in Test 5)
          ┌────────────────────────┼───────────────────────┼────────────────────────┐
          ▼                        ▼                       │                        ▼
┌───────────────────┐    ┌───────────────────┐             │              ┌───────────────────┐
│ Server A (node-a) │◄──►│ Server B (node-b) │◄───[iptables cut in Test 5]►│ Server C (node-c) │
│   10.10.0.11      │    │   10.10.0.12      │             │              │   10.10.0.13      │
├───────────────────┤    ├───────────────────┤             │              ├───────────────────┤
│ • Active DB (1/5) │    │ • Active DB (1/5) │             │              │ • Active DB (1/5) │
│ • Node Exp :9100  │    │ • Node Exp :9100  │             │              │ • Node Exp :9100  │
│ • DB Exporter     │    │ • DB Exporter     │             │              │ • DB Exporter     │
│ • chrony (NTP)    │    │ • chrony (NTP)    │             │              │ • chrony (NTP)    │
└───────────────────┘    └───────────────────┘             └──────────────┴───────────────────┘
          ▲                                                                         ▲
          └──────────────────────[iptables cut in Test 5]───────────────────────────┘
```

---

## 2. Network Topology and WAN Emulation

| Hostname | Role | Private IP (`eth1` / private NIC) | Public Exposure |
| :--- | :--- | :--- | :--- |
| `node-a` | Edge Database Node A (Branch 1) | `10.10.0.11/24` | SSH (`22`) restricted to researcher IP only |
| `node-b` | Edge Database Node B (Branch 2) | `10.10.0.12/24` | SSH (`22`) restricted to researcher IP only |
| `node-c` | Edge Database Node C (Branch 3) | `10.10.0.13/24` | SSH (`22`) restricted to researcher IP only |
| `bench-mon` | Server D (Benchmark & Monitoring) | `10.10.0.14/24` | SSH (`22`) restricted; Grafana (`3000`) via SSH tunnel/VPN |

### Latency Profiles
1. **Baseline LAN Profile (Default):** Unthrottled 1 Gbps private network (`< 1 ms` RTT), isolating engine CPU, serialization, and disk behavior.
2. **Optional Edge WAN Emulation Profile (`tc netem`):** Toggleable Linux traffic-control rule applied strictly to inter-node peer traffic (`10.10.0.11` ↔ `10.10.0.12` ↔ `10.10.0.13`) adding `30 ms ± 5 ms` RTT (`delay 15ms 2.5ms` per egress) while leaving Server D telemetry/workload paths unthrottled or selectively shaped per experiment.

---

## 3. Port and Firewall Matrix

All database and exporter ports are firewalled via UFW to accept connections **only from `10.10.0.0/24`** (and `localhost`). Public interfaces block all database and metrics traffic.

| Component | Client Port(s) | Inter-Node Replication / Consensus Port(s) | Prometheus Scrape Port(s) | Exporter / Endpoint |
| :--- | :--- | :--- | :--- | :--- |
| **OS / Host** | `22/tcp` (SSH) | `123/udp` (`chrony` NTP) | `9100/tcp` | `node_exporter` |
| **pgEdge (Spock)** | `5432/tcp` | `5432/tcp` (logical replication over TLS) | `9187/tcp` | `postgres_exporter` + custom Spock SQL queries |
| **Apache CouchDB** | `5984/tcp` | `5984/tcp` (HTTP/HTTPS `_replicator`) | `17986/tcp` | Native `/_prometheus` (`additional_port = true`, bound to private IP) |
| **Apache Cassandra** | `9042/tcp` (CQL) | `7000/tcp` (storage), `7001/tcp` (TLS), `7199/tcp` (JMX local) | `7070/tcp` | Prometheus JMX Exporter Java Agent |
| **TiDB Cluster** | `4000/tcp` (SQL) | `2379/tcp`, `2380/tcp` (PD), `20160/tcp` (TiKV Raft) | `10080/tcp` (TiDB), `2379/tcp` (PD), `20180/tcp` (TiKV) | Native `/metrics` endpoints |
| **MariaDB Galera** | `3306/tcp` (SQL) | `4567/tcp+udp` (Galera), `4568/tcp` (IST), `4444/tcp` (SST) | `9104/tcp` | `mysqld_exporter` |
| **Server D Stack** | `3000/tcp` (Grafana) | — | `9090/tcp` (Prometheus), `9091/tcp` (Pushgateway) | Native + Pushgateway |

> **Security Note on CouchDB Port `17986`:** CouchDB's `additional_port = true` Prometheus endpoint serves metrics without HTTP Basic Auth. `bind_address` in `local.ini` must be set strictly to the node's private IP (or `127.0.0.1` if proxied) and firewalled to `10.10.0.14` only.

---

## 4. Monitoring Isolation on Server D

To satisfy the requirement that **monitoring data be collected independently from benchmark execution**:

1. **Cgroup Resource Partitioning:** Server D separates services into two systemd slices:
   - `monitoring.slice`: Prometheus, Pushgateway, and Grafana receive guaranteed CPU weight and memory reservations (`MemoryMin=2G` on 8 GB hosts).
   - `benchmark.slice`: Workload generators run with capped CPU/memory ceilings (`CPUQuota` / `MemoryHigh`) so a saturated load test cannot starve Prometheus scrapes or Grafana queries.
2. **Pull vs. Push Telemetry Separation:** Prometheus pulls infrastructure and database metrics directly from Nodes A, B, and C on a fixed `5s` scrape interval during active experiments (`15s` idle). Benchmark client metrics (TPS, P50/P95/P99 latency, error counts) are pushed to Pushgateway (`:9091`) at step/run boundaries or exposed via a dedicated client `/metrics` endpoint.

---

## 5. Scoped Network Partition Architecture (Test 5 & Test 6)

A naive interface shutdown (`ip link set down`) on Node C would sever SSH control and Prometheus scraping from Server D, making it impossible to observe Node C's CPU, memory, queue growth, or local error rates while partitioned.

Instead, Test 5 applies **peer-scoped `iptables` / `nftables` rules** on Node C (and symmetrically on Nodes A and B to prevent asymmetric routing):

- **Blocked:** All `INPUT` and `OUTPUT` traffic between `10.10.0.13` (`node-c`) and `{10.10.0.11, 10.10.0.12}` (`node-a`, `node-b`). Existing established TCP sockets are also dropped/rejected immediately using `conntrack` state flushing (`conntrack -D`) or explicit `DROP` rules before `ESTABLISHED,RELATED` acceptance rules.
- **Preserved:** All traffic between `10.10.0.13` (`node-c`) and `10.10.0.14` (`bench-mon`), allowing Server D to continue sending test client requests to isolated Node C, collecting Prometheus scrapes (`:9100` + DB exporter), and executing recovery in Test 6.

---

## 6. Per-Database Deployment Architectures

Each candidate is deployed standalone on Servers A, B, and C, matching its official production architecture adapted to a 3-node edge topology:

### A. pgEdge (Spock) — Reference Architecture
- **Deployment:** Patched PostgreSQL (17 or 18) compiled from source with `pgEdge/spock` (5.0 / 6.0) on Nodes A, B, C (no commercial APT certificate required; optional Enterprise APT path also documented).
- **Replication Topology:** 3 autonomous PostgreSQL instances linked via a **6-subscription full mesh** (`A↔B`, `B↔C`, `A↔C`) using logical replication slots.
- **Conflict Handling:** `track_commit_timestamp = on`, `spock.conflict_resolution = 'last_update_wins'`, `spock.conflict_log_level = 'LOG'`, and `spock.exception_log` auditing. A supplementary test exercises Spock's CRDT-like `delta_apply` conflict-free numeric columns.

### B. Apache CouchDB — Offline-First Standalone Mesh
- **Deployment:** **Three independent single-node CouchDB 3.5.x instances** (`node-a`, `node-b`, `node-c`) rather than a 3-node Erlang shard cluster.
- **Rationale:** An Erlang-clustered CouchDB instance shards databases across nodes as a single logical server and breaks autonomous offline-first edge behavior. Deploying 3 standalone nodes linked by **6 continuous bidirectional `_replicator` documents** (`A↔B`, `B↔C`, `A↔C`) accurately models edge synchronization, local offline reads/writes, and MVCC `_conflicts` revision trees.
- **Monitoring:** Native `/_prometheus` on port `17986` scraped individually per node (never behind a round-robin load balancer).

### C. Apache Cassandra — Masterless Tunable Ring
- **Deployment:** 3-node Cassandra 5.0.x cluster on OpenJDK 17 (`node-a` & `node-b` as seeds), single datacenter (`dc1`), **`Replication Factor = 3`**.
- **Consistency Modes:** Tested under `LOCAL_QUORUM` (strong consistency: `R + W > RF`) and `LOCAL_ONE` / `ONE` (high availability / edge offline-write mode).
- **Recovery & Conflicts:** Cell-level Last-Write-Wins (microsecond timestamps, dependent on `chrony`); hinted handoff (`max_hint_window_ms = 10800000` / 3h) + `nodetool repair`.

### D. TiDB — Colocated Distributed NewSQL
- **Deployment:** Deployed via `tiup cluster` (v1.5+) running TiDB v8.5 LTS across 3 nodes. Each node colocates **1 TiDB server (SQL, `:4000`), 1 PD server (metadata/TSO, `:2379`), and 1 TiKV server (RocksDB + Raft, `:20160`)**, with `max-replicas = 3` so every Raft group spans all 3 physical hosts.
- **Resource Reality:** Because colocating TiDB + PD + TiKV on `4 GB` RAM risks Linux OOM kills, the `8 GB` uniform profile is strongly recommended; fallback `4 GB` configs explicitly cap TiKV `storage.block-cache.capacity` and TiDB `mem-quota-query`.

### E. MariaDB Galera Cluster — Virtually Synchronous Multi-Primary
- **Deployment:** MariaDB 11.8 LTS + `galera-4` across 3 nodes (`wsrep_cluster_address = "gcomm://10.10.0.11,10.10.0.12,10.10.0.13"`), `binlog_format = ROW`, `innodb_autoinc_lock_mode = 2`, `mariabackup` for SST, and `gcache.size` tuned (`512M`–`1G`) to favor fast Incremental State Transfer (IST) over full State Snapshot Transfer (SST).
- **Quorum & Conflicts:** Optimistic certification at commit (`wsrep_local_cert_failures` triggers rollback `Error 1213`). Loss of quorum (`1/3` isolated node) shifts the node to `Non-Primary`, blocking both writes and reads.
