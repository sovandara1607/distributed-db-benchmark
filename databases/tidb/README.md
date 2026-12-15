# TiDB v8.5 LTS Deployment Guide

## Architecture Summary
- **Engine & Components:** TiDB `v8.5.0` (Stateless SQL layer `:4000`), Placement Driver (`PD :2379`), and TiKV (`RocksDB + Raft :20160`), deployed via **TiUP** from `bench-mon` (`10.10.0.14`).
- **3-Node Colocated Edge Topology:** Each node (`node-a`, `node-b`, `node-c`) runs one TiDB, one PD, and one TiKV instance (`pd.replication.max-replicas: 3`), ensuring every Raft region replicates across all 3 physical hosts.
- **Consistency & Partition Semantics:** Strong consistency via Raft consensus and distributed 2PC. During Test 5 (Node C isolated), `node-a + node-b` retain Raft quorum (2/3), while isolated `node-c` **cannot write or serve linearizable reads**. This is strict CP behavior, not an implementation defect.
- **Hardware Profiles & OOM Warning:**
  - `topology-8gb.yaml` *(Recommended Uniform 4 vCPU / 8 GB RAM)*: Caps `tikv.storage.block-cache.capacity: "2GB"` and `tidb.mem-quota-query: 1073741824`.
  - `topology-4gb.yaml` *(Low-Memory Fallback 2 vCPU / 4 GB RAM)*: Aggressively caps `tikv.storage.block-cache.capacity: "512MB"`, RocksDB write buffers (`32MB`), and `tidb.mem-quota-query: 536870912` to mitigate Linux OOM kills under load.
- **Observability:** Native Prometheus endpoints scraped directly by Server D: TiDB `:10080/metrics`, PD `:2379/metrics`, TiKV `:20180/metrics`.

## Usage
```bash
# Deploy 3-node colocated TiDB v8.5.0 (8gb profile)
./scripts/deploy.sh tidb --reset --profile 8gb

# Single-node baseline for Test 1 (1 TiDB + 1 PD + 1 TiKV on node-a, max-replicas=1)
ansible-playbook -i infrastructure/ansible/inventory.ini databases/tidb/deploy.yml -e single_node=true
```
