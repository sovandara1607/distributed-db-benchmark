"""Deterministic dataset seeder for edge_accounts (default 100,000 records)."""

from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone

from benchmarks.common.adapters import PgEdgeAdapter, create_adapter
from benchmarks.common.config import NODE_IPS, branch_for_index, make_account_id, make_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed normalized edge_accounts dataset.")
    parser.add_argument("--technology", required=True, choices=["pgedge", "couchdb", "cassandra", "tidb", "mariadb-galera"])
    parser.add_argument("--host", default=NODE_IPS["node-a"])
    parser.add_argument("--records", type=int, default=100000)
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--cassandra-cl", default="LOCAL_QUORUM")
    args = parser.parse_args()

    adapter = create_adapter(args.technology, args.host, cassandra_cl=args.cassandra_cl)
    adapter.connect()
    t0 = time.monotonic()
    payload = make_payload("seed")
    now = datetime.now(timezone.utc)

    batch = []
    for idx in range(args.records):
        batch.append(
            {
                "account_id": make_account_id(idx),
                "branch_id": branch_for_index(idx),
                "balance": 1000,
                "version": 1,
                "payload": payload,
                "updated_at": now,
                "origin_node": "seed",
            }
        )
        if len(batch) >= args.batch_size:
            adapter.bulk_seed(batch)
            batch.clear()
    if batch:
        adapter.bulk_seed(batch)

    if isinstance(adapter, PgEdgeAdapter):
        with adapter._conn.cursor() as cur:
            for idx in range(100):
                cur.execute(
                    "INSERT INTO public.edge_counters(account_id, total_delta) VALUES (%s, 0) ON CONFLICT DO NOTHING;",
                    (make_account_id(idx),),
                )

    elapsed = round(time.monotonic() - t0, 2)
    total = adapter.count_accounts()
    adapter.close()
    print(f"Seeded {args.records} records into {args.technology} ({args.host}) in {elapsed}s; count={total}")


if __name__ == "__main__":
    main()
