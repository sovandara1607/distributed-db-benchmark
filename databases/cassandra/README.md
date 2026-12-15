# Apache Cassandra 5.0 Deployment Guide

## Architecture Summary
- **Engine & Runtime:** Apache Cassandra `5.0.x` on **OpenJDK 17** with G1GC.
- **Topology:**
  - **3-Node Ring (`RF=3`, Default):** `NetworkTopologyStrategy` (`dc1: 3`) across `node-a`, `node-b`, `node-c` (`seeds: 10.10.0.11,10.10.0.12`).
  - **Single-Node Baseline (`-e single_node=true`):** Single node on `node-a` with `dc1: 1` for **Test 1**.
- **Consistency & Recovery:**
  - Tunable consistency per query: tested at both `LOCAL_QUORUM` (CP strong consistency) and `LOCAL_ONE` (AP offline-write availability) during partition tests.
  - Conflict resolution via cell-level **Last-Write-Wins (LWW)** (microsecond timestamps, dependent on `< 2 ms` `chrony` sync).
  - Hinted handoff enabled (`max_hint_window: 3h`) + `nodetool repair` for extended outages.
- **Hardware Note:** 4 GB RAM is Cassandra's absolute sandbox minimum (`-Xms1536M -Xmx1536M`). Recommended Uniform `8 GB` profile allocates `-Xms2G -Xmx2G` plus healthy OS page cache.
- **Observability:** Prometheus JMX Exporter Java Agent (`v1.0.1`) attached in `cassandra-env.sh` exposing `:7070/metrics`.

## Usage
```bash
# Deploy 3-node Cassandra 5.0 ring
./scripts/deploy.sh cassandra --reset --profile 8gb
```
