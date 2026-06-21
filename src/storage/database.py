import sqlite3
import os
from pathlib import Path
from datetime import datetime


def get_connection(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(db_path: str) -> None:
    with get_connection(db_path) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS properties (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                source          TEXT NOT NULL,
                source_id       TEXT NOT NULL,
                unique_key      TEXT NOT NULL UNIQUE,
                url             TEXT,
                title           TEXT,
                price_lakh      REAL,
                area_sqft       REAL,
                bhk             INTEGER,
                locality        TEXT,
                city            TEXT DEFAULT 'Thane',
                property_type   TEXT DEFAULT 'unknown',
                possession      TEXT,
                developer       TEXT,
                image_url       TEXT,
                description     TEXT,
                floor           TEXT,
                amenities       TEXT,
                first_seen      TEXT NOT NULL,
                last_seen       TEXT NOT NULL,
                price_at_first_seen REAL
            );

            CREATE TABLE IF NOT EXISTS run_log (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                run_at          TEXT NOT NULL,
                sources_scraped TEXT,
                total_found     INTEGER DEFAULT 0,
                new_listings    INTEGER DEFAULT 0,
                price_changes   INTEGER DEFAULT 0,
                email_sent      INTEGER DEFAULT 0
            );
        """)
