-- Normalized schema for MariaDB Galera 11.8 LTS edge benchmarking
-- Replace placeholder passwords or override via deploy.yml environment variables.
CREATE DATABASE IF NOT EXISTS edge_bench;
USE edge_bench;

CREATE TABLE IF NOT EXISTS edge_accounts (
    account_id  VARCHAR(64) PRIMARY KEY,
    branch_id   INT NOT NULL,
    balance     BIGINT NOT NULL DEFAULT 0,
    version     INT NOT NULL DEFAULT 1,
    payload     VARCHAR(512) NOT NULL,
    updated_at  DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    origin_node VARCHAR(32) NOT NULL,
    KEY idx_branch_id (branch_id)
) ENGINE=InnoDB;

-- Dedicated benchmark client, SST, and exporter accounts
CREATE USER IF NOT EXISTS 'bench'@'10.10.0.%' IDENTIFIED BY 'BenchEdge2026!';
GRANT ALL PRIVILEGES ON edge_bench.* TO 'bench'@'10.10.0.%';

CREATE USER IF NOT EXISTS 'sstuser'@'10.10.0.%' IDENTIFIED BY 'SstEdge2026!';
CREATE USER IF NOT EXISTS 'sstuser'@'localhost' IDENTIFIED BY 'SstEdge2026!';
GRANT RELOAD, PROCESS, LOCK TABLES, BINLOG MONITOR ON *.* TO 'sstuser'@'10.10.0.%';
GRANT RELOAD, PROCESS, LOCK TABLES, BINLOG MONITOR ON *.* TO 'sstuser'@'localhost';

CREATE USER IF NOT EXISTS 'exporter'@'127.0.0.1' IDENTIFIED BY 'ExporterEdge2026!' WITH MAX_USER_CONNECTIONS 5;
GRANT PROCESS, REPLICATION CLIENT, SELECT ON *.* TO 'exporter'@'127.0.0.1';

FLUSH PRIVILEGES;
