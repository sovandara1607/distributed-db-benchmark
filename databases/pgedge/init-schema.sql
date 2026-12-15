-- Normalized schema for pgEdge (Spock) edge benchmarking
CREATE EXTENSION IF NOT EXISTS spock;
CREATE EXTENSION IF NOT EXISTS dblink;

CREATE TABLE IF NOT EXISTS public.edge_accounts (
    account_id  TEXT PRIMARY KEY,
    branch_id   SMALLINT NOT NULL,
    balance     BIGINT NOT NULL DEFAULT 0,
    version     INTEGER NOT NULL DEFAULT 1,
    payload     TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    origin_node TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_edge_accounts_branch
    ON public.edge_accounts (branch_id);

-- Companion table demonstrating Spock conflict-free delta_apply columns
CREATE TABLE IF NOT EXISTS public.edge_counters (
    account_id  TEXT PRIMARY KEY,
    total_delta BIGINT NOT NULL DEFAULT 0
);

ALTER TABLE public.edge_counters
    ALTER COLUMN total_delta SET NOT NULL;

ALTER TABLE public.edge_counters
    ALTER COLUMN total_delta SET (log_old_value = true, delta_apply_function = spock.delta_apply);

-- Register tables with the default Spock replication set if not already present
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM spock.tables
        WHERE set_name = 'default' AND relname = 'edge_accounts'
    ) THEN
        PERFORM spock.repset_add_table(
            set_name := 'default',
            relation := 'public.edge_accounts',
            synchronize_data := false
        );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM spock.tables
        WHERE set_name = 'default' AND relname = 'edge_counters'
    ) THEN
        PERFORM spock.repset_add_table(
            set_name := 'default',
            relation := 'public.edge_counters',
            synchronize_data := false
        );
    END IF;
END $$;
