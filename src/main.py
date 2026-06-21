"""
Property Alert — main orchestrator.
Runs all scrapers, filters results, detects changes, and sends email if needed.
"""
from __future__ import annotations
import asyncio
import logging
import os
from datetime import datetime
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .scrapers.acres99 import Acres99Scraper
from .scrapers.nobroker import NoBrokerScraper
from .scrapers.housing import HousingScraper
from .scrapers.google_serp import GoogleSerpScraper
from .scrapers.meta_ads import MetaAdsScraper
from .filters.matcher import PreferenceFilter
from .storage.database import init_db
from .storage.repository import PropertyRepository
from .notifications.email_sender import GmailSender, build_email_html
from .models.property import PropertyChange

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent


def load_config() -> tuple[dict, dict]:
    prefs_path = BASE_DIR / "config" / "preferences.yaml"
    settings_path = BASE_DIR / "config" / "settings.yaml"
    with open(prefs_path) as f:
        prefs = yaml.safe_load(f)
    with open(settings_path) as f:
        settings = yaml.safe_load(f)
    return prefs, settings


def setup_logging(settings: dict) -> None:
    log_cfg = settings.get("logging", {})
    level = getattr(logging, log_cfg.get("level", "INFO"))
    log_file = BASE_DIR / log_cfg.get("file", "logs/property_alert.log")
    log_file.parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )


async def run_scrapers(
    localities: list[str],
    city: str,
    scrape_cfg: dict,
    enabled_sources: list[str],
) -> dict[str, list]:
    """Run all enabled scrapers concurrently and return results per source."""
    scraper_map = {
        "99acres":   Acres99Scraper(scrape_cfg),
        "nobroker":  NoBrokerScraper(scrape_cfg),
        "housing":   HousingScraper(scrape_cfg),
        "google_ad": GoogleSerpScraper(scrape_cfg),
        "meta_ad":   MetaAdsScraper(scrape_cfg),
    }

    tasks = {
        name: scraper.scrape(localities, city)
        for name, scraper in scraper_map.items()
        if name in enabled_sources
    }

    results = {}
    for name, coro in tasks.items():
        try:
            logger.info(f"Starting scraper: {name}")
            results[name] = await coro
            logger.info(f"Scraper {name} returned {len(results[name])} listings")
        except Exception as e:
            logger.error(f"Scraper {name} failed: {e}", exc_info=True)
            results[name] = []

    return results


def run(enabled_sources: list[str] | None = None) -> None:
    """Main entry point — call this to run a full scrape + notify cycle."""
    load_dotenv(BASE_DIR / ".env")
    prefs, settings = load_config()
    setup_logging(settings)

    logger.info("=" * 60)
    logger.info(f"Property Alert started at {datetime.now().strftime('%Y-%m-%d %H:%M')}")

    search = prefs.get("search", {})
    city = search.get("city", "Thane")
    localities = search.get("localities", [])
    scrape_cfg = settings.get("scraping", {})
    db_path = str(BASE_DIR / settings.get("storage", {}).get("db_path", "data/properties.db"))

    if enabled_sources is None:
        enabled_sources = ["99acres", "nobroker", "housing", "google_ad", "meta_ad"]

    # Initialise DB
    init_db(db_path)
    repo = PropertyRepository(db_path)
    pref_filter = PreferenceFilter(prefs)

    # Run scrapers
    all_results = asyncio.run(run_scrapers(localities, city, scrape_cfg, enabled_sources))

    # Flatten, filter, and detect changes
    all_properties = [p for props in all_results.values() for p in props]
    matched = pref_filter.filter(all_properties)
    logger.info(f"Total after filtering: {len(matched)} / {len(all_properties)}")

    changes: list[PropertyChange] = []
    for prop in matched:
        change = repo.upsert(prop)
        if change:
            changes.append(change)

    new_count = sum(1 for c in changes if c.status == "new")
    price_change_count = sum(1 for c in changes if c.status in ("price_drop", "price_rise"))
    logger.info(f"Changes detected: {new_count} new, {price_change_count} price changes")

    if not changes:
        logger.info("No new listings or changes — skipping email.")
        repo.log_run(enabled_sources, len(matched), 0, 0, False)
        return

    # Send email
    user_cfg = prefs.get("user", {})
    # Support both single `email` and list `emails`
    user_emails = user_cfg.get("emails") or ([user_cfg["email"]] if user_cfg.get("email") else [])
    if not user_emails:
        logger.error("No recipient emails configured in preferences.yaml")
        return

    gmail = GmailSender(settings)
    today_str = datetime.now().strftime("%d %b %Y")
    subject = f"🏠 {new_count} New + {price_change_count} Updated Properties in Thane — {today_str}"
    html_body = build_email_html(changes, prefs)
    sent = gmail.send(to=user_emails, subject=subject, html_body=html_body)

    repo.log_run(
        sources=enabled_sources,
        total=len(matched),
        new=new_count,
        price_changes=price_change_count,
        email_sent=sent,
    )
    logger.info("Run complete.")
