-- Normalized schema for TiDB v8.5 LTS edge benchmarking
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
);

-- Dedicated benchmark account with remote host access across private subnet
CREATE USER IF NOT EXISTS 'bench'@'10.10.0.%' IDENTIFIED BY 'BenchEdge2026!';
GRANT ALL PRIVILEGES ON edge_bench.* TO 'bench'@'10.10.0.%';
FLUSH PRIVILEGES;
