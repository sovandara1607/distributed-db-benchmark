# Benchmarking Methodology

## 1. Dual-Layer Workload Strategy

Because the five evaluated databases expose fundamentally different query APIs (PostgreSQL SQL, CouchDB HTTP/JSON, Cassandra CQL, TiDB MySQL-compatible SQL, MariaDB SQL) and transaction semantics, using `pgbench` alone would be invalid. This project uses a **two-layer methodology**:

1. **Layer 1 — Normalized Cross-Engine Benchmark Suite (Primary Comparative Dataset):**
   A custom Python `asyncio` benchmark harness running on Server D executes logically equivalent operations against an identical domain entity (`edge_accounts`) across all five engines.
2. **Layer 2 — Native Engine Baselines (Validation & Saturation Reference):**
   Native tools (`pgbench`, `sysbench`, `cassandra-stress`, and CouchDB async HTTP bulk/point runner) establish each engine's unencumbered native ceiling and confirm that the Python client is not artificially throttling throughput.

---

## 2. Logical Dataset Specification (`edge_accounts`)

Every database is seeded with an identical initial logical dataset (default **`N = 100,000` records**, configurable via `--records`, ~35–50 MB raw logical payload plus indexes) representing distributed branch/edge accounts:

| Field | Logical Type | Purpose |
| :--- | :--- | :--- |
| `account_id` | UUID / String(36) Primary Key | Deterministic partitioned key (`00000000-0000-4000-8000-<12-digit-idx>`) |
| `branch_id` | Integer (`1`, `2`, `3`) | Maps record home to Edge Node A (`1`), B (`2`), or C (`3`) |
| `balance` | Signed 64-bit Integer | Numeric state updated in Tests 3, 4, and `delta_apply` comparisons |
| `version` | Integer (monotonically incremented by client) | Detects lost updates and stale reads during Tests 4–6 |
| `payload` | Fixed 256-byte ASCII string | Simulates realistic edge metadata footprint |
| `updated_at` | UTC Microsecond Timestamp | Tracks client write timestamp and replication visibility lag |
| `origin_node` | String (`node-a`, `node-b`, `node-c`) | Identifies last-winning writer in conflict and partition audits |

### Engine-Specific Schema Mapping
- **pgEdge (Spock) / MariaDB Galera / TiDB:** Relational table `edge_accounts` with `PRIMARY KEY (account_id)` and secondary index on `branch_id`. (For pgEdge `delta_apply` evaluation, a companion table `edge_counters(account_id PK, total_delta BIGINT)` is configured with Spock's `delta_apply` conflict-free column setting.)
- **Apache CouchDB:** Database `edge_accounts` storing JSON documents with `_id = account_id` and identical JSON fields, plus a Mango index on `branch_id`.
- **Apache Cassandra:** Keyspace `edge_bench` (`SimpleStrategy` or `NetworkTopologyStrategy`, `replication_factor = 3`), table `edge_accounts (account_id text PRIMARY KEY, branch_id int, balance bigint, version int, payload text, updated_at timestamp, origin_node text)`.

---

## 3. Experimental Test Matrix (Tests 1–7)

Every test follows a strict lifecycle: **Pre-flight clock/health check → 15s warm-up → Measured window (default 60s or fixed N-op batch) → Cooldown & Prometheus range capture**. Each experiment is repeated **at least 3 times** (`run_1`, `run_2`, `run_3`) with fresh deterministic seeds/clean state.

### Test 1: Baseline Performance (Single-Node, No Replication)
- **Setup:** Single node (`node-a`) with distributed replication disabled (standalone PostgreSQL without Spock subscriptions; standalone CouchDB without `_replicator`; Cassandra `RF=1`; standalone MariaDB with `wsrep_on=OFF`; 1-node TiDB).
- **Workloads:**
  - Read-only point lookups (`100% SELECT / GET` by `account_id`, 16 concurrent clients).
  - Write-only inserts/updates (`100% INSERT/UPDATE`, 16 concurrent clients).
  - Mixed OLTP (`70% Read / 30% Write`, 16 concurrent clients).
- **Recorded Metrics:** Read TPS, Write TPS, Average latency, P95 latency, P99 latency, CPU %, RAM usage.

### Test 2: Replication Performance (Unidirectional Propagation)
- **Setup:** Full 3-node replicated cluster active.
- **Workload:** Insert/update a controlled stream (`1,000` to `10,000` timestamped marker records) exclusively on **Node A**. A lightweight poller on Server D probes **Node B** and **Node C** for record visibility.
- **Recorded Metrics:** End-to-end replication delay (P50/P95/max ms), replication throughput (records/sec), total time to full cluster synchronization, replication errors/retries.

### Test 3: Distributed Write Performance (Non-Overlapping Keys)
- **Setup:** Full 3-node cluster active.
- **Workload:** Concurrent workers target disjoint key ranges (`branch_id=1` → Node A, `branch_id=2` → Node B, `branch_id=3` → Node C) for 60s across concurrency tiers (`8`, `16`, `32` clients per node).
- **Recorded Metrics:** Aggregate write TPS, per-node write TPS, average/P95/P99 commit latency, failed transactions (e.g., TiDB lock/region splits or Galera flow-control timeouts), write availability (%).

### Test 4: Conflict Resolution (Hot-Key Concurrent Contention)
- **Setup:** Full 3-node cluster active; 100 shared hot `account_id` keys.
- **Workload:** Synchronized barrier workers on Server D simultaneously issue `UPDATE` / `PUT` mutations to the *same* `account_id` on Node A, Node B, and Node C within sub-millisecond windows.
- **Expected Engine Behavior (Documented, Not Forced):**
  - **pgEdge (Spock):** Both writes commit locally; Spock resolves conflict via `last_update_wins` (and `delta_apply` in the counter sub-test); conflicts logged in `spock.exception_log` / `spock.subscription_stats`.
  - **CouchDB:** All writes succeed locally (`201/202`); `_replicator` propagates divergent branches into `_conflicts`; deterministic winner chosen for reads; losing revisions retained until app-level merge/delete cleanup runs.
  - **Cassandra:** Cell-level LWW silently retains highest microsecond timestamp across replicas.
  - **TiDB:** Pessimistic/optimistic locking serializes or aborts conflicting transactions (`Error 9007` write conflict); client must retry.
  - **MariaDB Galera:** Optimistic `wsrep` certification commits first transaction and rolls back conflicting transaction (`Error 1213` Deadlock); tracked via `wsrep_local_cert_failures`.
- **Recorded Metrics:** Total conflicts triggered, conflict detection mechanism, resolution/abort behavior, time to cluster convergence, final cross-node data equality check (`0` divergent rows after convergence).

### Test 5: Network Partition and Offline Operation
- **Setup:** Apply peer-scoped `iptables` partition isolating **Node C (`10.10.0.13`)** from **Nodes A & B (`10.10.0.11–12`)**, while keeping Server D (`10.10.0.14`) connected to all 3 nodes.
- **Workload:** Run mixed read/write workloads (`branch_id=1,2` on A/B; `branch_id=3` plus shared keys on isolated C) for 120 seconds.
- **Cassandra Dual-Mode Execution:** Executed twice for Cassandra—once at `CL=LOCAL_ONE` (AP mode) and once at `CL=LOCAL_QUORUM` (CP mode).
- **Investigated Outcomes:**
  - Accepted vs. rejected writes on majority (`A+B`) and minority (`C`).
  - Read availability on majority (`A+B`) and minority (`C`).
  - Queue/WAL/gcache/hint backlog growth on all nodes.
  - Honest documentation of quorum rejections (TiDB Raft, MariaDB Galera `Non-Primary` component, Cassandra `LOCAL_QUORUM` `UnavailableException`).

### Test 6: Recovery Performance
- **Setup:** Immediately following Test 5, remove `iptables` rules on Nodes A, B, C so Node C rejoins the network.
- **Measurements:**
  - Time to restore cluster health (`wsrep_local_state_comment = Synced`, Spock replication lag `0`, CouchDB `_active_tasks` pending `0`, TiKV Raft catch-up complete, Cassandra hints drained / `nodetool repair` completion).
  - Replication backlog size drained (WAL bytes, gcache/IST vs. SST, hints, pending docs).
  - Synchronization throughput (MB/s or records/sec).
  - Post-recovery consistency audit: row/document count + deterministic SHA-256 state hash across Nodes A, B, and C, plus accounting of any lost updates or surfaced `_conflicts`.

### Test 7: Scalability (1 vs. 2 vs. 3 Participating Nodes)
- **Setup:** Execute mixed OLTP and write-heavy workloads on **1-node**, **2-node**, and **3-node** cluster configurations where supported.
- **Quorum Caveat:** Explicitly record that 2-node TiDB (PD/TiKV Raft) and 2-node Galera have no fault tolerance (quorum of 2 is 2) and evaluate them strictly for scaling overhead rather than HA.
- **Recorded Metrics:** Aggregate TPS, P95/P99 latency, CPU %, memory usage, inter-node network traffic (bytes/sec), and replication overhead ratio relative to 1-node baseline.

---

## 4. Standardized Result Schema (JSON / CSV)

Every single test run produces one structured record in `results/raw/<technology>_test<N>_run<R>.json` and appends a row to `results/processed/summary.csv` containing **all 20 required fields**:

| # | Field Name | Type | Description |
| :--- | :--- | :--- | :--- |
| 1 | `technology` | string | `pgedge`, `couchdb`, `cassandra`, `tidb`, or `mariadb_galera` |
| 2 | `software_version` | string | Exact package/release tag (e.g., `spock-5.0.x`, `couchdb-3.5.4`) |
| 3 | `db_engine_version` | string | Underlying DB engine version (e.g., `PostgreSQL 17.x`, `MariaDB 11.8.x`) |
| 4 | `server_configuration` | string | Profile ID (`4vcpu-8gb-ssd` or `2vcpu-4gb-ssd`) |
| 5 | `dataset_size_mb` | float | Logical/on-disk dataset size at test start (MB) |
| 6 | `num_records` | int | Total seeded records (e.g., `100000`) |
| 7 | `concurrent_clients` | int | Active client worker count |
| 8 | `test_duration_sec` | float | Measured execution duration (excluding warm-up) |
| 9 | `network_conditions` | string | `lan-1gbps-0ms` or `wan-emulated-30ms` (+ partition flag) |
| 10 | `cpu_usage_pct` | float | Mean & peak CPU utilization across DB nodes (from Prometheus) |
| 11 | `memory_usage_mb` | float | Mean & peak RSS/working-set memory across DB nodes |
| 12 | `read_tps` | float | Completed read operations per second |
| 13 | `write_tps` | float | Completed write transactions/operations per second |
| 14 | `avg_latency_ms` | float | Mean client-observed latency (ms) |
| 15 | `p95_latency_ms` | float | 95th percentile latency (ms) |
| 16 | `p99_latency_ms` | float | 99th percentile latency (ms) |
| 17 | `replication_delay_ms` | float/null | Measured propagation lag (`null` for single-node Test 1) |
| 18 | `recovery_time_sec` | float/null | Time to full post-partition convergence (Test 6) |
| 19 | `error_count` | int | Total failed/aborted/timed-out operations (classified by type) |
| 20 | `data_consistency_result` | string | `CONSISTENT`, `DIVERGENT_CONFLICTS_LOGGED`, `LOST_UPDATES_DETECTED`, or `REJECTED_QUORUM` |

---

## 5. Statistical Processing and Grafana Dashboards

- **Aggregation (`≥ 3` Runs):** Python analysis scripts compute **mean**, **sample standard deviation (`s`)**, **coefficient of variation (`CV%`)**, and **min/max** across repetitions, and export comparison charts (Write TPS, Read TPS, Replication Latency, CPU/RAM footprint, Recovery Time, and 1→2→3 Node Scalability).
- **Grafana Dashboards (`monitoring/grafana/`):**
  1. **Infrastructure Monitoring:** CPU, RAM, disk IOPS/latency/capacity, NIC RX/TX throughput, packet drops (`node_exporter`).
  2. **Database Performance:** Active connections, read/write ops/sec, TPS, query latency, cache/buffer hit ratio.
  3. **Replication Monitoring:** Replication lag (bytes/ms), pending jobs/hints/gcache usage, replication error counters.
  4. **Benchmark Results:** Live Avg/P95/P99 latency, Read/Write TPS, error rate, and recovery timers (from Pushgateway).
  5. **Network Partition & Recovery:** Cross-node drop transitions, quorum/cluster-size state changes, backlog drain curves during Test 5 & Test 6.
