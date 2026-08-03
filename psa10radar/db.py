"""SQLite storage for sets, card populations, and price observations."""
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sets (
    id INTEGER PRIMARY KEY,
    year INTEGER NOT NULL,
    name TEXT NOT NULL UNIQUE,          -- GemRate/PSA set name, e.g. "Pokemon Japanese SV7-Stellar Miracle"
    code TEXT,                          -- set code usable in marketplace search, e.g. "SV7"
    total_graded INTEGER,
    total_gems INTEGER
);
CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY,
    set_id INTEGER NOT NULL REFERENCES sets(id),
    number TEXT NOT NULL,               -- card number as printed, e.g. "095"
    name TEXT NOT NULL,
    parallel TEXT,                      -- "Base", "Master Ball Reverse", ...
    pop10 INTEGER NOT NULL,             -- PSA 10 population (gems)
    pop9 INTEGER,
    pop_total INTEGER,
    UNIQUE (set_id, number, name, parallel)
);
CREATE TABLE IF NOT EXISTS prices (
    id INTEGER PRIMARY KEY,
    card_id INTEGER NOT NULL REFERENCES cards(id),
    fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
    min_ask INTEGER,                    -- lowest PSA10 asking price, JPY
    median_ask INTEGER,
    n_listings INTEGER NOT NULL,
    sample_title TEXT,
    sample_link TEXT,
    sold_median_90d INTEGER,
    sold_n_90d INTEGER,
    sold_median_30d INTEGER,
    sold_n_30d INTEGER,
    sold_last_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_prices_card ON prices(card_id, fetched_at);
CREATE TABLE IF NOT EXISTS trades (
    card_id INTEGER NOT NULL REFERENCES cards(id),
    price INTEGER NOT NULL,
    sold_at TEXT NOT NULL,
    UNIQUE (card_id, sold_at, price)
);
CREATE INDEX IF NOT EXISTS idx_trades_card ON trades(card_id, sold_at);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(prices)")}
    for col, typ in [("sold_median_90d", "INTEGER"), ("sold_n_90d", "INTEGER"),
                     ("sold_median_30d", "INTEGER"), ("sold_n_30d", "INTEGER"),
                     ("sold_last_at", "TEXT"), ("catalog_id", "INTEGER"),
                     ("image_url", "TEXT")]:
        if col not in have:
            conn.execute(f"ALTER TABLE prices ADD COLUMN {col} {typ}")
    conn.commit()
    return conn


def upsert_set(conn, year, name, code, total_graded=None, total_gems=None) -> int:
    conn.execute(
        """INSERT INTO sets (year, name, code, total_graded, total_gems) VALUES (?,?,?,?,?)
           ON CONFLICT(name) DO UPDATE SET year=excluded.year, code=excluded.code,
             total_graded=COALESCE(excluded.total_graded, sets.total_graded),
             total_gems=COALESCE(excluded.total_gems, sets.total_gems)""",
        (year, name, code, total_graded, total_gems))
    conn.commit()
    return conn.execute("SELECT id FROM sets WHERE name=?", (name,)).fetchone()[0]


def upsert_card(conn, set_id, number, name, parallel, pop10, pop9, pop_total) -> int:
    conn.execute(
        """INSERT INTO cards (set_id, number, name, parallel, pop10, pop9, pop_total)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(set_id, number, name, parallel) DO UPDATE SET
             pop10=excluded.pop10, pop9=excluded.pop9, pop_total=excluded.pop_total""",
        (set_id, number, name, parallel, pop10, pop9, pop_total))
    return conn.execute(
        "SELECT id FROM cards WHERE set_id=? AND number=? AND name=? AND parallel IS ?",
        (set_id, number, name, parallel)).fetchone()[0]


def insert_price(conn, card_id, min_ask, median_ask, n_listings, sample_title, sample_link):
    conn.execute(
        "INSERT INTO prices (card_id, min_ask, median_ask, n_listings, sample_title, sample_link) VALUES (?,?,?,?,?,?)",
        (card_id, min_ask, median_ask, n_listings, sample_title, sample_link))
    conn.commit()


def insert_trades(conn, card_id, trades):
    conn.executemany(
        "INSERT OR IGNORE INTO trades (card_id, price, sold_at) VALUES (?,?,?)",
        [(card_id, p, at) for p, at in trades])
    conn.commit()


def update_sales(conn, price_id, h):
    conn.execute("""UPDATE prices SET catalog_id=?, sold_median_90d=?, sold_n_90d=?,
        sold_median_30d=?, sold_n_30d=?, sold_last_at=? WHERE id=?""",
        (h.get("catalog_id"), h.get("sold_median_90d"), h.get("sold_n_90d"),
         h.get("sold_median_30d"), h.get("sold_n_30d"), h.get("sold_last_at"), price_id))
    conn.commit()


def latest_prices(conn):
    """card joined with its most recent price row."""
    return conn.execute("""
        SELECT c.id AS card_id, s.name AS set_name, s.code AS set_code, s.year,
               c.number, c.name, c.parallel, c.pop10, c.pop9, c.pop_total,
               p.min_ask, p.median_ask, p.n_listings, p.sample_title, p.sample_link, p.fetched_at,
               p.sold_median_90d, p.sold_n_90d, p.sold_median_30d, p.sold_n_30d, p.sold_last_at,
               p.catalog_id, p.image_url, p.id AS price_id
        FROM cards c
        JOIN sets s ON s.id = c.set_id
        JOIN prices p ON p.card_id = c.id
        WHERE p.id = (SELECT id FROM prices WHERE card_id = c.id ORDER BY fetched_at DESC, id DESC LIMIT 1)
    """).fetchall()
