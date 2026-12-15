# Monitoring Exporters Reference

Each database node (`node-a`, `node-b`, `node-c`) runs `node_exporter` continuously on port `9100`, plus **one** database-specific exporter or native metrics endpoint matching the currently active database candidate.

## Port & Target Mapping

| Candidate | Exporter / Endpoint | Scrape Port | Target File (`monitoring/prometheus/targets/`) |
| :--- | :--- | :--- | :--- |
| **Host OS (All)** | `node_exporter` (`v1.8.2`) | `:9100/metrics` | `nodes.json` |
| **pgEdge (Spock)** | `postgres_exporter` + `postgres_spock_queries.yaml` | `:9187/metrics` | `pgedge.json` |
| **Apache CouchDB** | Native Prometheus (`/_prometheus` on `additional_port`) | `:17986/_prometheus` | `couchdb.json` |
| **Apache Cassandra** | Prometheus JMX Exporter Java Agent | `:7070/metrics` | `cassandra.json` |
| **TiDB Cluster** | Native TiDB (`:10080`), PD (`:2379`), TiKV (`:20180`) | `:10080`, `:2379`, `:20180` | `tidb.json` |
| **MariaDB Galera** | `mysqld_exporter` (`--collect.info_schema.innodb_metrics`, `wsrep`) | `:9104/metrics` | `mariadb-galera.json` |

## Switching the Active Database Scrape Target

`prometheus.yml` scrapes `targets/active_db.json` via `file_sd_configs` (`refresh_interval: 5s`). When deploying a database candidate in Phase 4, copy its target JSON over `active_db.json` on Server D (`bench-mon`):

```bash
cp /etc/prometheus/targets/<candidate>.json /etc/prometheus/targets/active_db.json
```

When tearing down between candidates (`reset-nodes.yml`), reset `active_db.json` back to `[]`.

## CouchDB `local.ini` Snippet (Security Requirement)

CouchDB's `additional_port = true` serves `/_prometheus` without authentication. Bind strictly to the node's private IP and restrict port `17986` to `10.10.0.14` (`bench-mon`) in UFW:

```ini
[prometheus]
additional_port = true
bind_address = 10.10.0.11 ; replace per node (10.10.0.11 / .12 / .13)
port = 17986
```
