from __future__ import annotations
import asyncio
import logging
import re
from playwright.async_api import async_playwright
from .base import BaseScraper
from ..models.property import Property

logger = logging.getLogger(__name__)


class NoBrokerScraper(BaseScraper):
    source_name = "nobroker"
    BASE_URL = "https://www.nobroker.in"

    async def scrape(self, localities: list[str], city: str) -> list[Property]:
        results: list[Property] = []
        async with async_playwright() as pw:
            browser, context = await self._new_browser(pw)
            page = await context.new_page()
            try:
                for locality in localities:
                    locality_slug = locality.replace(" ", "%20")
                    url = (
                        f"{self.BASE_URL}/property/residential/buy/{city}/"
                        f"?city={city}&locality={locality_slug}"
                    )
                    logger.info(f"[nobroker] Scraping {locality}: {url}")
                    ok = await self._safe_goto(page, url)
                    if not ok:
                        continue

                    # NoBroker uses infinite scroll — scroll down twice to load more
                    for _ in range(2):
                        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                        await asyncio.sleep(2)

                    props = await self._extract_listings(page, locality, city)
                    logger.info(f"[nobroker] Found {len(props)} in {locality}")
                    results.extend(props)
                    await asyncio.sleep(self.delay)
            finally:
                await browser.close()
        return results

    async def _extract_listings(self, page, locality: str, city: str) -> list[Property]:
        props: list[Property] = []
        try:
            await page.wait_for_selector(
                ".nobroker-list-card, [class*='card'], [class*='listing-card']",
                timeout=15000,
            )
        except Exception:
            logger.warning(f"[nobroker] Listing container not found for {locality}")
            return props

        cards = await page.query_selector_all(
            ".nobroker-list-card, [class*='shell-card'], [class*='listing-card']"
        )

        for card in cards:
            try:
                prop = await self._parse_card(card, locality, city)
                if prop:
                    props.append(prop)
            except Exception as e:
                logger.debug(f"[nobroker] Card parse error: {e}")
        return props

    async def _parse_card(self, card, locality: str, city: str):
        text = (await card.inner_text()).strip()
        if not text or len(text) < 20:
            return None

        link = await card.query_selector("a[href]")
        href = await link.get_attribute("href") if link else ""
        url = href if href.startswith("http") else (self.BASE_URL + href) if href else ""
        if not url:
            return None

        source_id = self.extract_source_id_from_url(url)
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

        possession = None
        m = re.search(
            r"(ready|ready to move|possession[:\s]+\w+ ?\d{4}|\w+ \d{4})",
            text, re.I
        )
        if m:
            possession = m.group(0).strip()

        img = await card.query_selector("img[src]")
        image_url = await img.get_attribute("src") if img else None

        dev_m = re.search(r"(?:by|builder)[:\s]+([A-Z][A-Za-z &.]+)", text)
        developer = dev_m.group(1).strip() if dev_m else None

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
