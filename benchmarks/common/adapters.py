"""Unified database adapters for pgEdge, CouchDB, Cassandra, TiDB, and MariaDB Galera."""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .config import CREDS, host_to_node_name


class BaseAdapter(ABC):
    technology: str

    def __init__(self, host: str) -> None:
        self.host = host
        self.node_name = host_to_node_name(host)

    @abstractmethod
    def connect(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    @abstractmethod
    def server_versions(self) -> Tuple[str, str]:
        """Return (software_version, db_engine_version)."""

    @abstractmethod
    def insert_account(self, row: Dict[str, Any]) -> None: ...

    @abstractmethod
    def get_account(self, account_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def update_account(
        self, account_id: str, delta_balance: int, new_version: int, origin_node: str, payload: str
    ) -> None: ...

    @abstractmethod
    def bulk_seed(self, rows: List[Dict[str, Any]]) -> None: ...

    @abstractmethod
    def count_accounts(self) -> int: ...

    @abstractmethod
    def dataset_size_mb(self) -> float: ...

    @abstractmethod
    def fetch_rows_by_ids(self, account_ids: List[str]) -> Dict[str, Dict[str, Any]]: ...

    def fetch_state_hash(self, account_ids: List[str]) -> Tuple[str, Dict[str, Dict[str, Any]]]:
        """Compute deterministic SHA-256 hash over (account_id, balance, version, origin_node)."""
        rows = self.fetch_rows_by_ids(account_ids)
        h = hashlib.sha256()
        for aid in sorted(account_ids):
            r = rows.get(aid)
            if r is None:
                h.update(f"{aid}:MISSING\n".encode())
            else:
                h.update(f"{aid}:{r['balance']}:{r['version']}:{r['origin_node']}\n".encode())
        return h.hexdigest(), rows

    def classify_error(self, exc: Exception) -> str:
        return type(exc).__name__


class PgEdgeAdapter(BaseAdapter):
    technology = "pgedge"

    def __init__(self, host: str) -> None:
        super().__init__(host)
        self._conn = None

    def connect(self) -> None:
        import psycopg

        self._conn = psycopg.connect(
            host=self.host,
            port=5432,
            dbname=CREDS.pgedge_db,
            user=CREDS.pgedge_user,
            password=CREDS.pgedge_pass,
            autocommit=True,
            connect_timeout=5,
        )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def server_versions(self) -> Tuple[str, str]:
        with self._conn.cursor() as cur:
            cur.execute("SHOW server_version;")
            pg_ver = cur.fetchone()[0]
            cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'spock';")
            row = cur.fetchone()
            spock_ver = f"spock-{row[0]}" if row else "spock-none"
        return spock_ver, f"PostgreSQL {pg_ver}"

    def insert_account(self, row: Dict[str, Any]) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.edge_accounts(account_id, branch_id, balance, version, payload, updated_at, origin_node)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (account_id) DO UPDATE SET
                  balance = EXCLUDED.balance,
                  version = EXCLUDED.version,
                  payload = EXCLUDED.payload,
                  updated_at = EXCLUDED.updated_at,
                  origin_node = EXCLUDED.origin_node;
                """,
                (
                    row["account_id"],
                    row["branch_id"],
                    row["balance"],
                    row["version"],
                    row["payload"],
                    row["updated_at"],
                    row["origin_node"],
                ),
            )

    def get_account(self, account_id: str) -> Optional[Dict[str, Any]]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT account_id, branch_id, balance, version, payload, updated_at, origin_node "
                "FROM public.edge_accounts WHERE account_id = %s;",
                (account_id,),
            )
            r = cur.fetchone()
        if not r:
            return None
        return {
            "account_id": r[0],
            "branch_id": r[1],
            "balance": r[2],
            "version": r[3],
            "payload": r[4],
            "updated_at": r[5].isoformat() if hasattr(r[5], "isoformat") else str(r[5]),
            "origin_node": r[6],
        }

    def update_account(
        self, account_id: str, delta_balance: int, new_version: int, origin_node: str, payload: str
    ) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE public.edge_accounts
                SET balance = balance + %s,
                    version = %s,
                    payload = %s,
                    updated_at = clock_timestamp(),
                    origin_node = %s
                WHERE account_id = %s;
                """,
                (delta_balance, new_version, payload, origin_node, account_id),
            )

    def update_delta_counter(self, account_id: str, delta: int) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE public.edge_counters SET total_delta = total_delta + %s WHERE account_id = %s;",
                (delta, account_id),
            )

    def bulk_seed(self, rows: List[Dict[str, Any]]) -> None:
        with self._conn.cursor() as cur:
            with cur.copy(
                "COPY public.edge_accounts (account_id, branch_id, balance, version, payload, updated_at, origin_node) FROM STDIN"
            ) as copy:
                for r in rows:
                    copy.write_row(
                        (
                            r["account_id"],
                            r["branch_id"],
                            r["balance"],
                            r["version"],
                            r["payload"],
                            r["updated_at"],
                            r["origin_node"],
                        )
                    )

    def count_accounts(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM public.edge_accounts;")
            return int(cur.fetchone()[0])

    def dataset_size_mb(self) -> float:
        with self._conn.cursor() as cur:
            cur.execute("SELECT pg_total_relation_size('public.edge_accounts') / 1048576.0;")
            return round(float(cur.fetchone()[0]), 2)

    def fetch_rows_by_ids(self, account_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not account_ids:
            return {}
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT account_id, branch_id, balance, version, origin_node "
                "FROM public.edge_accounts WHERE account_id = ANY(%s);",
                (account_ids,),
            )
            return {
                r[0]: {"account_id": r[0], "branch_id": r[1], "balance": r[2], "version": r[3], "origin_node": r[4]}
                for r in cur.fetchall()
            }

    def spock_stats(self) -> Dict[str, int]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(SUM(n_conflicts), 0), COALESCE(SUM(n_errors), 0) FROM spock.subscription_stats;"
            )
            c, e = cur.fetchone()
            cur.execute(
                "SELECT COALESCE(MAX(pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn)), 0) "
                "FROM pg_replication_slots WHERE slot_type = 'logical';"
            )
            lag = cur.fetchone()[0]
        return {"conflicts": int(c), "errors": int(e), "max_wal_lag_bytes": int(lag)}


class CouchDBAdapter(BaseAdapter):
    technology = "couchdb"

    def __init__(self, host: str) -> None:
        super().__init__(host)
        self._client = None
        self._base = f"http://{self.host}:5984/{CREDS.couch_db}"

    def connect(self) -> None:
        import httpx

        self._client = httpx.Client(
            auth=(CREDS.couch_user, CREDS.couch_pass),
            timeout=httpx.Timeout(5.0, connect=3.0),
        )

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def server_versions(self) -> Tuple[str, str]:
        r = self._client.get(f"http://{self.host}:5984/")
        r.raise_for_status()
        ver = r.json().get("version", "unknown")
        return f"couchdb-{ver}", f"Apache CouchDB {ver}"

    def insert_account(self, row: Dict[str, Any]) -> None:
        doc = {
            "_id": row["account_id"],
            "branch_id": row["branch_id"],
            "balance": row["balance"],
            "version": row["version"],
            "payload": row["payload"],
            "updated_at": row["updated_at"].isoformat() if hasattr(row["updated_at"], "isoformat") else str(row["updated_at"]),
            "origin_node": row["origin_node"],
        }
        existing = self._client.get(f"{self._base}/{row['account_id']}")
        if existing.status_code == 200:
            doc["_rev"] = existing.json()["_rev"]
        resp = self._client.put(f"{self._base}/{row['account_id']}", json=doc)
        resp.raise_for_status()

    def get_account(self, account_id: str) -> Optional[Dict[str, Any]]:
        resp = self._client.get(f"{self._base}/{account_id}")
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        d = resp.json()
        return {
            "account_id": d["_id"],
            "branch_id": d["branch_id"],
            "balance": d["balance"],
            "version": d["version"],
            "payload": d["payload"],
            "updated_at": d["updated_at"],
            "origin_node": d["origin_node"],
            "_rev": d["_rev"],
        }

    def update_account(
        self, account_id: str, delta_balance: int, new_version: int, origin_node: str, payload: str
    ) -> None:
        resp = self._client.get(f"{self._base}/{account_id}")
        resp.raise_for_status()
        d = resp.json()
        d["balance"] = int(d["balance"]) + delta_balance
        d["version"] = new_version
        d["origin_node"] = origin_node
        d["payload"] = payload
        d["updated_at"] = datetime.now(timezone.utc).isoformat()
        put_resp = self._client.put(f"{self._base}/{account_id}", json=d)
        put_resp.raise_for_status()

    def bulk_seed(self, rows: List[Dict[str, Any]]) -> None:
        docs = [
            {
                "_id": r["account_id"],
                "branch_id": r["branch_id"],
                "balance": r["balance"],
                "version": r["version"],
                "payload": r["payload"],
                "updated_at": r["updated_at"].isoformat() if hasattr(r["updated_at"], "isoformat") else str(r["updated_at"]),
                "origin_node": r["origin_node"],
            }
            for r in rows
        ]
        resp = self._client.post(f"{self._base}/_bulk_docs", json={"docs": docs})
        resp.raise_for_status()

    def count_accounts(self) -> int:
        resp = self._client.get(self._base)
        resp.raise_for_status()
        return int(resp.json().get("doc_count", 0))

    def dataset_size_mb(self) -> float:
        resp = self._client.get(self._base)
        resp.raise_for_status()
        sizes = resp.json().get("sizes", {})
        return round(float(sizes.get("active", 0)) / 1048576.0, 2)

    def fetch_rows_by_ids(self, account_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not account_ids:
            return {}
        resp = self._client.post(f"{self._base}/_all_docs", params={"include_docs": "true"}, json={"keys": account_ids})
        resp.raise_for_status()
        out: Dict[str, Dict[str, Any]] = {}
        for item in resp.json().get("rows", []):
            doc = item.get("doc")
            if doc and not doc.get("_deleted"):
                out[doc["_id"]] = {
                    "account_id": doc["_id"],
                    "branch_id": doc["branch_id"],
                    "balance": doc["balance"],
                    "version": doc["version"],
                    "origin_node": doc["origin_node"],
                }
        return out

    def count_and_resolve_conflicts(self, account_ids: List[str], resolve: bool = True) -> int:
        """Inspect _conflicts arrays and optionally merge via LWW + delete losing revisions."""
        conflicts_found = 0
        for aid in account_ids:
            r = self._client.get(f"{self._base}/{aid}", params={"conflicts": "true"})
            if r.status_code != 200:
                continue
            doc = r.json()
            revs = doc.get("_conflicts", [])
            if not revs:
                continue
            conflicts_found += len(revs)
            if not resolve:
                continue
            candidates = [doc]
            for rev in revs:
                cr = self._client.get(f"{self._base}/{aid}", params={"rev": rev})
                if cr.status_code == 200:
                    candidates.append(cr.json())
            winner = max(candidates, key=lambda c: c.get("updated_at", ""))
            merged = dict(winner)
            merged["_rev"] = doc["_rev"]
            bulk = [merged] + [{"_id": aid, "_rev": rev, "_deleted": True} for rev in revs]
            self._client.post(f"{self._base}/_bulk_docs", json={"docs": bulk}).raise_for_status()
        return conflicts_found

    def pending_replication_tasks(self) -> int:
        resp = self._client.get(f"http://{self.host}:5984/_active_tasks")
        resp.raise_for_status()
        pending = 0
        for t in resp.json():
            if t.get("type") == "replication":
                pending += int(t.get("changes_pending") or 0)
        return pending

    def classify_error(self, exc: Exception) -> str:
        import httpx

        if isinstance(exc, httpx.HTTPStatusError):
            return f"HTTP_{exc.response.status_code}"
        return type(exc).__name__


class CassandraAdapter(BaseAdapter):
    technology = "cassandra"

    def __init__(self, host: str, consistency_level: str = "LOCAL_QUORUM") -> None:
        super().__init__(host)
        self.cl_name = consistency_level
        self._cluster = None
        self._session = None
        self._cl = None

    def connect(self) -> None:
        from cassandra import ConsistencyLevel
        from cassandra.cluster import Cluster
        from cassandra.policies import DCAwareRoundRobinPolicy

        self._cl = getattr(ConsistencyLevel, self.cl_name)
        self._cluster = Cluster(
            [self.host],
            port=9042,
            load_balancing_policy=DCAwareRoundRobinPolicy(local_dc="dc1"),
            connect_timeout=5.0,
        )
        self._session = self._cluster.connect(CREDS.cassandra_keyspace)

    def close(self) -> None:
        if self._cluster is not None:
            self._cluster.shutdown()
            self._cluster = None
            self._session = None

    def server_versions(self) -> Tuple[str, str]:
        row = self._session.execute("SELECT release_version FROM system.local;").one()
        ver = row.release_version if row else "5.0"
        return f"cassandra-{ver}", f"Apache Cassandra {ver}"

    def insert_account(self, row: Dict[str, Any]) -> None:
        from cassandra.query import SimpleStatement

        stmt = SimpleStatement(
            "INSERT INTO edge_accounts (account_id, branch_id, balance, version, payload, updated_at, origin_node) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            consistency_level=self._cl,
        )
        self._session.execute(
            stmt,
            (
                row["account_id"],
                row["branch_id"],
                row["balance"],
                row["version"],
                row["payload"],
                row["updated_at"],
                row["origin_node"],
            ),
        )

    def get_account(self, account_id: str) -> Optional[Dict[str, Any]]:
        from cassandra.query import SimpleStatement

        stmt = SimpleStatement(
            "SELECT account_id, branch_id, balance, version, payload, updated_at, origin_node "
            "FROM edge_accounts WHERE account_id = %s",
            consistency_level=self._cl,
        )
        r = self._session.execute(stmt, (account_id,)).one()
        if not r:
            return None
        return {
            "account_id": r.account_id,
            "branch_id": r.branch_id,
            "balance": r.balance,
            "version": r.version,
            "payload": r.payload,
            "updated_at": r.updated_at.isoformat() if hasattr(r.updated_at, "isoformat") else str(r.updated_at),
            "origin_node": r.origin_node,
        }

    def update_account(
        self, account_id: str, delta_balance: int, new_version: int, origin_node: str, payload: str
    ) -> None:
        from cassandra.query import SimpleStatement

        # Cassandra has no atomic read-modify-write without LWT; read then write for normalized balance update
        cur = self.get_account(account_id)
        new_bal = (cur["balance"] if cur else 0) + delta_balance
        stmt = SimpleStatement(
            "UPDATE edge_accounts SET balance = %s, version = %s, payload = %s, updated_at = %s, origin_node = %s "
            "WHERE account_id = %s",
            consistency_level=self._cl,
        )
        self._session.execute(stmt, (new_bal, new_version, payload, datetime.now(timezone.utc), origin_node, account_id))

    def bulk_seed(self, rows: List[Dict[str, Any]]) -> None:
        from cassandra.concurrent import execute_concurrent_with_args

        prep = self._session.prepare(
            "INSERT INTO edge_accounts (account_id, branch_id, balance, version, payload, updated_at, origin_node) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        prep.consistency_level = self._cl
        params = [
            (r["account_id"], r["branch_id"], r["balance"], r["version"], r["payload"], r["updated_at"], r["origin_node"])
            for r in rows
        ]
        execute_concurrent_with_args(self._session, prep, params, concurrency=64)

    def count_accounts(self) -> int:
        from cassandra.query import SimpleStatement

        stmt = SimpleStatement("SELECT count(*) FROM edge_accounts", consistency_level=self._cl)
        return int(self._session.execute(stmt).one()[0])

    def dataset_size_mb(self) -> float:
        # Estimated from system_views if available; fallback to row count * ~350B
        return round((self.count_accounts() * 350.0) / 1048576.0, 2)

    def fetch_rows_by_ids(self, account_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for aid in account_ids:
            r = self.get_account(aid)
            if r:
                out[aid] = {
                    "account_id": r["account_id"],
                    "branch_id": r["branch_id"],
                    "balance": r["balance"],
                    "version": r["version"],
                    "origin_node": r["origin_node"],
                }
        return out


class _MySQLWireAdapter(BaseAdapter):
    """Shared MySQL-protocol adapter for TiDB (:4000) and MariaDB Galera (:3306)."""

    def __init__(self, host: str, port: int, user: str, password: str, database: str) -> None:
        super().__init__(host)
        self._port = port
        self._user = user
        self._password = password
        self._database = database
        self._conn = None

    def connect(self) -> None:
        import pymysql

        self._conn = pymysql.connect(
            host=self.host,
            port=self._port,
            user=self._user,
            password=self._password,
            database=self._database,
            autocommit=True,
            connect_timeout=5,
            read_timeout=10,
            write_timeout=10,
        )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def insert_account(self, row: Dict[str, Any]) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO edge_accounts(account_id, branch_id, balance, version, payload, updated_at, origin_node)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                  balance = VALUES(balance),
                  version = VALUES(version),
                  payload = VALUES(payload),
                  updated_at = VALUES(updated_at),
                  origin_node = VALUES(origin_node)
                """,
                (
                    row["account_id"],
                    row["branch_id"],
                    row["balance"],
                    row["version"],
                    row["payload"],
                    row["updated_at"].strftime("%Y-%m-%d %H:%M:%S.%f"),
                    row["origin_node"],
                ),
            )

    def get_account(self, account_id: str) -> Optional[Dict[str, Any]]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT account_id, branch_id, balance, version, payload, updated_at, origin_node "
                "FROM edge_accounts WHERE account_id = %s",
                (account_id,),
            )
            r = cur.fetchone()
        if not r:
            return None
        return {
            "account_id": r[0],
            "branch_id": r[1],
            "balance": r[2],
            "version": r[3],
            "payload": r[4],
            "updated_at": r[5].isoformat() if hasattr(r[5], "isoformat") else str(r[5]),
            "origin_node": r[6],
        }

    def update_account(
        self, account_id: str, delta_balance: int, new_version: int, origin_node: str, payload: str
    ) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE edge_accounts
                SET balance = balance + %s,
                    version = %s,
                    payload = %s,
                    updated_at = NOW(6),
                    origin_node = %s
                WHERE account_id = %s
                """,
                (delta_balance, new_version, payload, origin_node, account_id),
            )

    def bulk_seed(self, rows: List[Dict[str, Any]]) -> None:
        with self._conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO edge_accounts(account_id, branch_id, balance, version, payload, updated_at, origin_node)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE balance = VALUES(balance)
                """,
                [
                    (
                        r["account_id"],
                        r["branch_id"],
                        r["balance"],
                        r["version"],
                        r["payload"],
                        r["updated_at"].strftime("%Y-%m-%d %H:%M:%S.%f"),
                        r["origin_node"],
                    )
                    for r in rows
                ],
            )

    def count_accounts(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM edge_accounts")
            return int(cur.fetchone()[0])

    def dataset_size_mb(self) -> float:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(SUM(data_length + index_length) / 1048576.0, 0) "
                "FROM information_schema.tables WHERE table_schema = %s AND table_name = 'edge_accounts'",
                (self._database,),
            )
            return round(float(cur.fetchone()[0]), 2)

    def fetch_rows_by_ids(self, account_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not account_ids:
            return {}
        placeholders = ",".join(["%s"] * len(account_ids))
        with self._conn.cursor() as cur:
            cur.execute(
                f"SELECT account_id, branch_id, balance, version, origin_node "
                f"FROM edge_accounts WHERE account_id IN ({placeholders})",
                tuple(account_ids),
            )
            return {
                r[0]: {"account_id": r[0], "branch_id": r[1], "balance": r[2], "version": r[3], "origin_node": r[4]}
                for r in cur.fetchall()
            }

    def classify_error(self, exc: Exception) -> str:
        args = getattr(exc, "args", ())
        if args and isinstance(args[0], int):
            return f"MYSQL_ERR_{args[0]}"
        return type(exc).__name__


class TiDBAdapter(_MySQLWireAdapter):
    technology = "tidb"

    def __init__(self, host: str) -> None:
        super().__init__(host, 4000, CREDS.tidb_user, CREDS.tidb_pass, CREDS.tidb_db)

    def server_versions(self) -> Tuple[str, str]:
        with self._conn.cursor() as cur:
            cur.execute("SELECT VERSION();")
            ver = str(cur.fetchone()[0])
        return f"tidb-{ver}", f"TiDB {ver}"


class MariaDBGaleraAdapter(_MySQLWireAdapter):
    technology = "mariadb_galera"

    def __init__(self, host: str) -> None:
        super().__init__(host, 3306, CREDS.galera_user, CREDS.galera_pass, CREDS.galera_db)

    def server_versions(self) -> Tuple[str, str]:
        with self._conn.cursor() as cur:
            cur.execute("SELECT VERSION();")
            ver = str(cur.fetchone()[0])
        return f"galera-{ver}", f"MariaDB {ver}"

    def wsrep_status(self) -> Dict[str, str]:
        with self._conn.cursor() as cur:
            cur.execute("SHOW STATUS LIKE 'wsrep_%'")
            return {k: v for k, v in cur.fetchall()}


def create_adapter(technology: str, host: str, cassandra_cl: str = "LOCAL_QUORUM") -> BaseAdapter:
    tech = technology.lower().replace("-", "_")
    if tech == "pgedge":
        return PgEdgeAdapter(host)
    if tech == "couchdb":
        return CouchDBAdapter(host)
    if tech == "cassandra":
        return CassandraAdapter(host, consistency_level=cassandra_cl)
    if tech == "tidb":
        return TiDBAdapter(host)
    if tech in ("mariadb_galera", "galera"):
        return MariaDBGaleraAdapter(host)
    raise ValueError(f"Unsupported technology: {technology}")
