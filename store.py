import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from app import Handler


@contextmanager
def database(path):
    with closing(sqlite3.connect(path, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        with connection:
            yield connection


def database_path(service):
    path = Path(os.environ.get("DATA_DIR", "./data")) / f"{service}.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


class DatabaseHandler(Handler):
    def check_ready(self):
        with database(self.server.db) as connection:
            connection.execute("SELECT 1")
