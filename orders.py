import json
import logging
import os
from datetime import datetime, timezone

from app import IdempotencyConflict, UpstreamUnavailable, normalize_id, normalize_order, serve, upstream
from store import DatabaseHandler, database, database_path


def initialize(path):
    with database(path) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                request TEXT NOT NULL,
                created_at TEXT NOT NULL,
                result TEXT
            )
            """
        )


def order_view(row):
    status = json.loads(row["result"]) if row["result"] else {"status": "PENDING"}
    return {
        "order_id": row["order_id"],
        "created_at": row["created_at"],
        "items": json.loads(row["request"]),
        **status,
    }


def start_order(path, order_id, items):
    request = json.dumps(items)
    with database(path) as connection:
        connection.execute(
            """
            INSERT INTO orders (order_id, request, created_at)
            VALUES (?, ?, ?) ON CONFLICT (order_id) DO NOTHING
            """,
            (order_id, request, datetime.now(timezone.utc).isoformat()),
        )
        row = connection.execute(
            "SELECT * FROM orders WHERE order_id = ?", (order_id,)
        ).fetchone()
        if row["request"] != request:
            raise IdempotencyConflict
        return order_view(row)


def finish_order(path, order_id, result):
    with database(path) as connection:
        connection.execute(
            "UPDATE orders SET result = ? WHERE order_id = ? AND result IS NULL",
            (json.dumps(result), order_id),
        )
        row = connection.execute(
            "SELECT * FROM orders WHERE order_id = ?", (order_id,)
        ).fetchone()
        return order_view(row)


def find_order(path, order_id):
    with database(path) as connection:
        row = connection.execute(
            "SELECT * FROM orders WHERE order_id = ?", (order_id,)
        ).fetchone()
        return order_view(row) if row else None


class OrdersHandler(DatabaseHandler):
    service = "orders"
    inventory_url = os.environ.get("INVENTORY_URL", "http://127.0.0.1:8082").rstrip("/")

    def route(self, method, path):
        if method == "GET" and path == "/products":
            return upstream(self.inventory_url, "/products")
        if method == "GET" and path.startswith("/orders/"):
            order_id = normalize_id(path.removeprefix("/orders/"))
            order = find_order(self.server.db, order_id)
            if order:
                return 200, order
        if method == "POST" and path == "/orders":
            return self.place_order()
        return super().route(method, path)

    def place_order(self):
        order_id, items = normalize_order(self.read_json())
        order = start_order(self.server.db, order_id, items)
        if order["status"] != "PENDING":
            return 200, order

        try:
            status, result = upstream(
                self.inventory_url, "/reservations", {"order_id": order_id, "items": items}
            )
        except UpstreamUnavailable:
            logging.warning("order_id=%s status=PENDING inventory=unavailable", order_id)
            return 202, order

        if status != 200:
            logging.warning("order_id=%s status=PENDING inventory_http=%s", order_id, status)
            return 202, order

        order = finish_order(self.server.db, order_id, result)
        logging.info("order_id=%s status=%s", order_id, order["status"])
        return 200, order


if __name__ == "__main__":
    db = database_path(OrdersHandler.service)
    initialize(db)
    serve(OrdersHandler, db=db)
