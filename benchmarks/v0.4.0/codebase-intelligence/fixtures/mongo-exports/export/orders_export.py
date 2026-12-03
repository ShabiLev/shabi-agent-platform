"""Synthetic Mongo export fixture: pure functions over in-memory documents, no connection string, no real tenant."""
SAMPLE_ORDERS = [
    {"_id": 1, "tenant": "tenant-a", "total": 10.5, "receipt": {"id": "r-1"}},
    {"_id": 2, "tenant": "tenant-a", "total": 4.0, "receipt": None},
    {"_id": 3, "tenant": "tenant-b", "total": 7.25, "receipt": {"id": "r-3"}},
]


def orders_pipeline(tenant: str) -> list[dict]:
    return [{"$match": {"tenant": tenant}}, {"$group": {"_id": "$tenant", "total": {"$sum": "$total"}, "count": {"$sum": 1}}}]


def export_rows(tenant: str) -> list[tuple]:
    return [(d["_id"], d["total"], (d.get("receipt") or {}).get("id", "")) for d in SAMPLE_ORDERS if d["tenant"] == tenant]
