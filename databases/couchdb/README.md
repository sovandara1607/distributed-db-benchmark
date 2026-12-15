# Apache CouchDB 3.5 Deployment Guide

## Architecture Summary
- **Engine & Topology:** **Three independent standalone CouchDB 3.5 nodes** (`single_node = true` on `node-a`, `node-b`, `node-c`) interconnected via **6 continuous bidirectional `_replicator` documents** (`node-a ↔ node-b ↔ node-c ↔ node-a`).
- **Why Standalone + `_replicator` (Not Erlang Cluster Mode):** CouchDB's Erlang cluster mode shards databases across nodes like a single logical server, which disables autonomous offline-first edge behavior. Deploying 3 standalone instances with continuous `_replicator` accurately models edge replication, local offline reads/writes during partitions, and MVCC `_conflicts` preservation.
- **Conflict Behavior:** CouchDB never runs inline merge logic during sync; divergent branches are preserved in `_conflicts`, with a deterministic winning revision selected for reads until an application resolver merges and marks losing revisions `"_deleted": true`.
- **Observability:** Native Prometheus endpoint on port `17986` (`/_prometheus`) bound strictly to each node's private IP (`additional_port = true`).

## Usage
```bash
# Deploy 3 standalone CouchDB nodes + 6 continuous _replicator jobs
./scripts/deploy.sh couchdb --reset --profile 8gb

# Single-node baseline (Test 1)
ansible-playbook -i infrastructure/ansible/inventory.ini databases/couchdb/deploy.yml -e single_node=true
```
