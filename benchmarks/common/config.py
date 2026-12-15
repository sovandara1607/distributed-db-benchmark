"""Central configuration, node topology, and deterministic key helpers."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List

NODE_IPS: Dict[str, str] = {
    "node-a": os.environ.get("NODE_A_IP", "10.10.0.11"),
    "node-b": os.environ.get("NODE_B_IP", "10.10.0.12"),
    "node-c": os.environ.get("NODE_C_IP", "10.10.0.13"),
    "bench-mon": os.environ.get("BENCH_MON_IP", "10.10.0.14"),
}

DB_NODE_NAMES: List[str] = ["node-a", "node-b", "node-c"]
DB_NODE_IPS: List[str] = [NODE_IPS["node-a"], NODE_IPS["node-b"], NODE_IPS["node-c"]]

IP_TO_NODE_NAME: Dict[str, str] = {v: k for k, v in NODE_IPS.items()}

PROMETHEUS_URL: str = os.environ.get("PROMETHEUS_URL", "http://127.0.0.1:9090")
PUSHGATEWAY_URL: str = os.environ.get("PUSHGATEWAY_URL", "http://10.10.0.14:9091")


@dataclass(frozen=True)
class Credentials:
    pgedge_user: str = os.environ.get("PGEDGE_USER", "bench")
    pgedge_pass: str = os.environ.get("PGEDGE_PASS", "BenchEdge2026!")
    pgedge_db: str = os.environ.get("PGEDGE_DB", "bench")

    couch_user: str = os.environ.get("COUCH_USER", "admin")
    couch_pass: str = os.environ.get("COUCH_PASS", "BenchEdge2026!")
    couch_db: str = os.environ.get("COUCH_DB", "edge_accounts")

    cassandra_keyspace: str = os.environ.get("CASSANDRA_KS", "edge_bench")

    tidb_user: str = os.environ.get("TIDB_USER", "bench")
    tidb_pass: str = os.environ.get("TIDB_PASS", "BenchEdge2026!")
    tidb_db: str = os.environ.get("TIDB_DB", "edge_bench")

    galera_user: str = os.environ.get("GALERA_USER", "bench")
    galera_pass: str = os.environ.get("GALERA_PASS", "BenchEdge2026!")
    galera_db: str = os.environ.get("GALERA_DB", "edge_bench")


CREDS = Credentials()

DEFAULT_PAYLOAD_256B: str = ("E" * 240) + "-edge-bench-0001"


def make_account_id(idx: int) -> str:
    """Return deterministic UUID-formatted account_id for index idx."""
    return f"00000000-0000-4000-8000-{idx:012d}"


def make_payload(seed_tag: str = "init") -> str:
    """Return a deterministic 256-byte ASCII payload tagged with seed_tag."""
    prefix = f"{seed_tag}:"
    if len(prefix) >= 256:
        return prefix[:256]
    return prefix + ("X" * (256 - len(prefix)))


def branch_for_index(idx: int) -> int:
    """Partition indices evenly across branches 1, 2, 3."""
    return (idx % 3) + 1


def host_to_node_name(host: str) -> str:
    """Resolve IP or hostname to canonical node name."""
    return IP_TO_NODE_NAME.get(host, host)
