# MariaDB Galera Cluster 11.8 LTS Deployment Guide

## Architecture Summary
- **Engine & Replication:** MariaDB `11.8 LTS` + `galera-4` (`libgalera_smm.so`) providing **virtually synchronous multi-primary** InnoDB clustering.
- **Topology:**
  - **3-Node Multi-Primary (Default):** `gcomm://10.10.0.11,10.10.0.12,10.10.0.13`, `mariabackup` SST, `gcache.size=1G` (`8gb`) or `512M` (`4gb`) to favor fast Incremental State Transfer (IST) on short partitions.
  - **Single-Node Baseline (`-e single_node=true`):** `wsrep_on=OFF` on `node-a` for **Test 1**.
- **Conflict & Partition Semantics:**
  - Concurrent row conflicts fail optimistic `wsrep` certification (`wsrep_local_cert_failures`) and roll back with SQL `Error 1213` (Deadlock).
  - Under Test 5 (Node C isolated), `node-a + node-b` retain the Primary Component (2/3 majority), while isolated `node-c` transitions to `Non-Primary` and rejects both reads and writes (`Error 1047`).
- **Observability:** `mysqld_exporter` (`v0.16.0`) on `:9104` scraping InnoDB and `wsrep_*` status metrics.

## Usage
```bash
# Deploy 3-node MariaDB Galera 11.8 LTS cluster
./scripts/deploy.sh mariadb-galera --reset --profile 8gb

# Single-node baseline (Test 1)
ansible-playbook -i infrastructure/ansible/inventory.ini databases/mariadb-galera/deploy.yml -e single_node=true
```
