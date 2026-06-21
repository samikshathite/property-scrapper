from __future__ import annotations
import sqlite3
from datetime import datetime
from typing import Optional
from ..models.property import Property, PropertyChange
from .database import get_connection


class PropertyRepository:
    def __init__(self, db_path: str):
        self.db_path = db_path

    def _conn(self) -> sqlite3.Connection:
        return get_connection(self.db_path)

    def upsert(self, prop: Property) -> Optional[PropertyChange]:
        """
        Insert property if new, update last_seen if exists.
        Returns a PropertyChange if the property is new or has meaningful changes,
        otherwise returns None (meaning: skip, nothing to report).
        """
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM properties WHERE unique_key = ?", (prop.unique_key,)
            ).fetchone()

            if row is None:
                conn.execute("""
                    INSERT INTO properties
                        (source, source_id, unique_key, url, title, price_lakh,
                         area_sqft, bhk, locality, city, property_type, possession,
                         developer, image_url, description, floor, amenities,
                         first_seen, last_seen, price_at_first_seen)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    prop.source, prop.source_id, prop.unique_key, prop.url, prop.title,
                    prop.price_lakh, prop.area_sqft, prop.bhk, prop.locality, prop.city,
                    prop.property_type, prop.possession, prop.developer, prop.image_url,
                    prop.description, prop.floor, ",".join(prop.amenities),
                    now, now, prop.price_lakh
                ))
                return PropertyChange(property=prop, status="new")

            # Property exists — check for meaningful changes
            old_price = row["price_lakh"]
            old_type = row["property_type"]
            change: Optional[PropertyChange] = None

            if prop.price_lakh and old_price and abs(prop.price_lakh - old_price) >= 0.5:
                status = "price_drop" if prop.price_lakh < old_price else "price_rise"
                change = PropertyChange(
                    property=prop, status=status, old_price_lakh=old_price
                )

            elif old_type != prop.property_type and prop.property_type != "unknown":
                change = PropertyChange(
                    property=prop, status="status_change", old_property_type=old_type
                )

            # Always update last_seen and latest values
            conn.execute("""
                UPDATE properties
                SET last_seen = ?, price_lakh = ?, property_type = ?,
                    possession = ?, title = ?, url = ?, image_url = ?
                WHERE unique_key = ?
            """, (
                now, prop.price_lakh, prop.property_type,
                prop.possession, prop.title, prop.url, prop.image_url,
                prop.unique_key
            ))
            return change

    def log_run(self, sources: list[str], total: int, new: int,
                price_changes: int, email_sent: bool) -> None:
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO run_log
                    (run_at, sources_scraped, total_found, new_listings, price_changes, email_sent)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                datetime.utcnow().isoformat(),
                ",".join(sources), total, new, price_changes, int(email_sent)
            ))

    def get_all_today(self) -> list[dict]:
        today = datetime.utcnow().date().isoformat()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM properties WHERE last_seen >= ?", (today,)
            ).fetchall()
        return [dict(r) for r in rows]
