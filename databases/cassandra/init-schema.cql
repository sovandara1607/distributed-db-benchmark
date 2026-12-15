-- Normalized schema for Apache Cassandra 5.0 edge benchmarking
-- Note: For Test 1 single-node baseline, alter replication factor to 'dc1': 1.
CREATE KEYSPACE IF NOT EXISTS edge_bench
WITH replication = {
    'class': 'NetworkTopologyStrategy',
    'dc1': 3
};

CREATE TABLE IF NOT EXISTS edge_bench.edge_accounts (
    account_id  text PRIMARY KEY,
    branch_id   int,
    balance     bigint,
    version     int,
    payload     text,
    updated_at  timestamp,
    origin_node text
);

CREATE INDEX IF NOT EXISTS idx_edge_accounts_branch
    ON edge_bench.edge_accounts (branch_id);
