from __future__ import annotations
import re
import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Optional
from playwright.async_api import async_playwright, Browser, Page, BrowserContext

from ..models.property import Property

logger = logging.getLogger(__name__)


class BaseScraper(ABC):
    source_name: str = "base"

    def __init__(self, settings: dict):
        self.headless: bool = settings.get("headless", True)
        self.slow_mo: int = settings.get("slow_mo_ms", 50)
        self.delay: float = settings.get("delay_between_pages", 4)
        self.timeout: int = settings.get("page_load_timeout", 45) * 1000  # ms
        self.max_retries: int = settings.get("max_retries", 3)

    @abstractmethod
    async def scrape(self, localities: list[str], city: str) -> list[Property]:
        """Return a list of Property objects."""
        ...

    async def _new_browser(self, playwright) -> tuple[Browser, BrowserContext]:
        browser = await playwright.chromium.launch(
            headless=self.headless,
            slow_mo=self.slow_mo,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
            ],
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 768},
            locale="en-IN",
            timezone_id="Asia/Kolkata",
        )
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
        return browser, context

    async def _safe_goto(self, page: Page, url: str, retries: int = 3) -> bool:
        for attempt in range(retries):
            try:
                await page.goto(url, timeout=self.timeout, wait_until="domcontentloaded")
                await asyncio.sleep(self.delay)
                return True
            except Exception as e:
                logger.warning(f"[{self.source_name}] Attempt {attempt+1} failed for {url}: {e}")
                await asyncio.sleep(2 ** attempt)
        return False

    # ── Parsing helpers (regex-based, resilient to DOM changes) ─────────────

    @staticmethod
    def parse_price_lakh(text: str) -> Optional[float]:
        """Extract price in lakhs from strings like '₹85 Lac', '1.2 Cr', '75L'."""
        text = text.replace(",", "").replace("₹", "").strip()
        cr = re.search(r"([\d.]+)\s*(?:cr|crore)", text, re.I)
        if cr:
            return float(cr.group(1)) * 100
        lac = re.search(r"([\d.]+)\s*(?:l(?:ac|akh)?|lacs?)", text, re.I)
        if lac:
            return float(lac.group(1))
        return None

    @staticmethod
    def parse_area_sqft(text: str) -> Optional[float]:
        """Extract area from strings like '850 sq.ft', '1200 sqft', '95 sq.m'."""
        sqm = re.search(r"([\d.]+)\s*sq\.?\s*m", text, re.I)
        if sqm:
            return round(float(sqm.group(1)) * 10.764, 1)
        sqft = re.search(r"([\d,]+)\s*sq\.?\s*(?:ft|feet|foot)", text, re.I)
        if sqft:
            return float(sqft.group(1).replace(",", ""))
        return None

    @staticmethod
    def parse_bhk(text: str) -> Optional[int]:
        m = re.search(r"(\d)\s*(?:bhk|bedroom|bed)", text, re.I)
        if m:
            return int(m.group(1))
        return None

    @staticmethod
    def detect_property_type(text: str) -> str:
        text_l = text.lower()
        if any(k in text_l for k in ["ready to move", "ready-to-move", "rtm", "ready possession"]):
            return "ready_to_move"
        if any(k in text_l for k in ["under construction", "new launch", "upcoming", "pre-launch"]):
            return "under_construction"
        return "unknown"

    @staticmethod
    def extract_source_id_from_url(url: str) -> str:
        """Try to pull a numeric listing ID from a URL; fall back to URL hash."""
        m = re.search(r"[/-](\d{6,})", url)
        if m:
            return m.group(1)
        import hashlib
        return hashlib.md5(url.encode()).hexdigest()[:16]
