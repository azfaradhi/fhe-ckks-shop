import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")


class Database:
    def __init__(self, path, catalog_file):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        catalog = json.loads(Path(catalog_file).read_text(encoding="utf-8"))
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        finally:
            conn.close()
        with self.write() as conn:
            conn.execute("DELETE FROM products")
            conn.execute("DELETE FROM discounts")
            conn.executemany(
                "INSERT INTO products VALUES (:product_id, :numeric_id, :name, :price)", catalog["products"])
            conn.executemany(
                "INSERT INTO discounts VALUES (:code, :numeric_id, :percent, :fixed)", catalog["discounts"])

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    @contextmanager
    def read(self):
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self):
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()
