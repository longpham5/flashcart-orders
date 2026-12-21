import json
import logging
import os
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler
from uuid import UUID

OPENER = build_opener(ProxyHandler({}))


class IdempotencyConflict(Exception):
    """The caller reused an order ID with different items."""


class BadRequest(Exception):
    pass


class UpstreamUnavailable(Exception):
    pass


def normalize_id(value):
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise BadRequest("order_id phải là UUID hợp lệ.") from None


def normalize_order(payload):
    if not isinstance(payload, dict):
        raise BadRequest("Dữ liệu đơn hàng không hợp lệ.")
    order_id = normalize_id(payload.get("order_id"))
    items = payload.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 12:
        raise BadRequest("Giỏ hàng phải có từ 1 đến 12 sản phẩm.")

    normalized = {}
    for item in items:
        if not isinstance(item, dict):
            raise BadRequest("Sản phẩm không hợp lệ.")
        sku, quantity = item.get("sku"), item.get("quantity")
        if not isinstance(sku, str) or not re.fullmatch(r"[a-z0-9-]{1,32}", sku):
            raise BadRequest("SKU không hợp lệ.")
        if type(quantity) is not int or not 1 <= quantity <= 10 or sku in normalized:
            raise BadRequest("Mỗi SKU cần số lượng từ 1 đến 10 và chỉ xuất hiện một lần.")
        normalized[sku] = quantity

    return order_id, [
        {"sku": sku, "quantity": quantity} for sku, quantity in sorted(normalized.items())
    ]


def upstream(base, path, payload=None, timeout=3):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        base + path,
        data=body,
        headers={"Content-Type": "application/json"} if body is not None else {},
    )
    try:
        try:
            response = OPENER.open(request, timeout=timeout)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)
    except (URLError, OSError, ValueError) as error:
        raise UpstreamUnavailable from error


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        logging.info("%s %s", self.service, fmt % args)

    def send(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            logging.info("%s client closed connection", self.service)

    def json_response(self, status, payload):
        self.send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                  "application/json; charset=utf-8")

    def read_json(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 32768:
                raise ValueError
            return json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError):
            raise BadRequest("Request body phải là JSON, tối đa 32 KB.") from None

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def handle_request(self, method):
        try:
            path = urlsplit(self.path).path
            if method == "GET" and path in {"/healthz", "/readyz"}:
                if path == "/readyz":
                    self.check_ready()
                self.json_response(200, {"status": "ok", "service": self.service})
                return

            response = self.route(method, path)
            if response is not None:
                self.json_response(*response)
        except BadRequest as error:
            self.json_response(400, {"error": str(error)})
        except IdempotencyConflict:
            self.json_response(409, {"error": "Mã đơn đã được dùng cho một giỏ hàng khác."})
        except UpstreamUnavailable:
            logging.warning("%s upstream unavailable path=%s", self.service, self.path)
            self.json_response(503, {"error": "Dịch vụ đang bận. Vui lòng thử lại."})
        except sqlite3.Error:
            logging.exception("%s database error", self.service)
            self.json_response(503, {"error": "Dữ liệu tạm thời chưa sẵn sàng."})

    def check_ready(self):
        pass

    def route(self, method, path):
        return 404, {"error": "Không tìm thấy tài nguyên."}


def serve(handler, *, db=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    with ThreadingHTTPServer((host, port), handler) as server:
        server.db = db
        logging.info("%s listening at %s", handler.service, server.server_address)
        server.serve_forever()
