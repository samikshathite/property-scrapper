from __future__ import annotations
import asyncio
import logging
import re
from playwright.async_api import async_playwright
from .base import BaseScraper
from ..models.property import Property

logger = logging.getLogger(__name__)

# Locality slug map for 99acres search URLs
LOCALITY_SLUGS = {
    "Majiwada":            "majiwada",
    "Panchpakhadi":        "panchpakhadi",
    "Pokhran Road No 1":   "pokhran-road-no-1",
    "Pokhran Road No 2":   "pokhran-road-no-2",
    "Upvan":               "upvan-thane",
    "Vasant Vihar":        "vasant-vihar-thane",
    "Saket":               "saket-thane",
    "Wagale Estate":       "wagle-estate",
    "Shree Nagar":         "shreenagar-thane",
}


class Acres99Scraper(BaseScraper):
    source_name = "99acres"
    BASE_URL = "https://www.99acres.com"

    async def scrape(self, localities: list[str], city: str) -> list[Property]:
        results: list[Property] = []
        async with async_playwright() as pw:
            browser, context = await self._new_browser(pw)
            page = await context.new_page()
            try:
                for locality in localities:
                    slug = LOCALITY_SLUGS.get(locality, locality.lower().replace(" ", "-"))
                    url = (
                        f"{self.BASE_URL}/property-for-sale-in-{slug}"
                        f"-locality-thane-ffid?preference=S&res_com=R"
                    )
                    logger.info(f"[99acres] Scraping {locality}: {url}")
                    ok = await self._safe_goto(page, url)
                    if not ok:
                        continue
                    props = await self._extract_listings(page, locality, city)
                    logger.info(f"[99acres] Found {len(props)} listings in {locality}")
                    results.extend(props)
                    await asyncio.sleep(self.delay)
            finally:
                await browser.close()
        return results

    async def _extract_listings(self, page, locality: str, city: str) -> list[Property]:
        props: list[Property] = []
        try:
            # Wait for listing cards to appear
            await page.wait_for_selector(
                '[data-label="CARD"], .srpTuple__container, [class*="srpTuple"], [class*="card"]',
                timeout=15000
            )
        except Exception:
            logger.warning(f"[99acres] Listing container not found for {locality}")
            return props

        # Grab all listing card elements
        cards = await page.query_selector_all(
            '[data-label="CARD"], .srpTuple__container, [class*="srpTuple__"]'
        )
        if not cards:
            # Fallback: grab all anchor tags that look like listings
            cards = await page.query_selector_all('article, [class*="listing"]')

        for card in cards:
            try:
                prop = await self._parse_card(card, locality, city)
                if prop:
                    props.append(prop)
            except Exception as e:
                logger.debug(f"[99acres] Card parse error: {e}")
        return props

    async def _parse_card(self, card, locality: str, city: str):
        text = (await card.inner_text()).strip()
        if not text or len(text) < 20:
            return None

        # URL
        link = await card.query_selector("a[href]")
        href = await link.get_attribute("href") if link else ""
        url = href if href.startswith("http") else (self.BASE_URL + href) if href else ""
        if not url:
            return None

        source_id = self.extract_source_id_from_url(url)

        # Title — first non-empty line usually contains BHK + type
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        title = lines[0] if lines else text[:80]

        price_lakh = None
        area_sqft = None
        for line in lines:
            if price_lakh is None:
                price_lakh = self.parse_price_lakh(line)
            if area_sqft is None:
                area_sqft = self.parse_area_sqft(line)

        bhk = self.parse_bhk(text)
        prop_type = self.detect_property_type(text)

        # Possession — look for year or month pattern
        possession = None
        m = re.search(
            r"(ready|possession[:\s]+[a-z]+ ?\d{4}|dec \d{4}|jun \d{4}|mar \d{4}|immediately)",
            text, re.I
        )
        if m:
            possession = m.group(0).strip()

        # Developer — look for "by <Name>" pattern
        dev_m = re.search(r"by\s+([A-Z][A-Za-z &.]+)", text)
        developer = dev_m.group(1).strip() if dev_m else None

        # Image
        img = await card.query_selector("img[src]")
        image_url = await img.get_attribute("src") if img else None

        return Property(
            source=self.source_name,
            source_id=source_id,
            url=url,
            title=title,
            price_lakh=price_lakh,
            area_sqft=area_sqft,
            bhk=bhk,
            locality=locality,
            city=city,
            property_type=prop_type,
            possession=possession,
            developer=developer,
            image_url=image_url,
            description=text[:300],
        )
