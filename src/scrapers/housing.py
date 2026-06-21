from __future__ import annotations
import asyncio
import logging
import re
from playwright.async_api import async_playwright
from .base import BaseScraper
from ..models.property import Property

logger = logging.getLogger(__name__)

LOCALITY_SLUGS = {
    "Majiwada":            "majiwada",
    "Panchpakhadi":        "panchpakhadi",
    "Pokhran Road No 1":   "pokhran-road-no-1",
    "Pokhran Road No 2":   "pokhran-road-no-2",
    "Upvan":               "upvan",
    "Vasant Vihar":        "vasant-vihar",
    "Saket":               "saket",
    "Wagale Estate":       "wagle-estate",
    "Shree Nagar":         "shreenagar",
}


class HousingScraper(BaseScraper):
    source_name = "housing"
    BASE_URL = "https://housing.com"

    async def scrape(self, localities: list[str], city: str) -> list[Property]:
        results: list[Property] = []
        async with async_playwright() as pw:
            browser, context = await self._new_browser(pw)
            page = await context.new_page()
            try:
                for locality in localities:
                    slug = LOCALITY_SLUGS.get(locality, locality.lower().replace(" ", "-"))
                    url = (
                        f"{self.BASE_URL}/in/buy/{slug}-thane"
                        f"/residential-real-estate"
                    )
                    logger.info(f"[housing] Scraping {locality}: {url}")
                    ok = await self._safe_goto(page, url)
                    if not ok:
                        continue

                    # Housing.com uses lazy loading
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                    await asyncio.sleep(2)

                    props = await self._extract_listings(page, locality, city)
                    logger.info(f"[housing] Found {len(props)} in {locality}")
                    results.extend(props)
                    await asyncio.sleep(self.delay)
            finally:
                await browser.close()
        return results

    async def _extract_listings(self, page, locality: str, city: str) -> list[Property]:
        props: list[Property] = []
        try:
            await page.wait_for_selector(
                "[data-testid='listing-card'], [class*='propertyCard'], "
                "[class*='listing-card'], [class*='card-container']",
                timeout=15000,
            )
        except Exception:
            logger.warning(f"[housing] Listing container not found for {locality}")
            return props

        cards = await page.query_selector_all(
            "[data-testid='listing-card'], [class*='propertyCard'], "
            "[class*='listing-card'], [class*='card-container']"
        )

        for card in cards:
            try:
                prop = await self._parse_card(card, locality, city)
                if prop:
                    props.append(prop)
            except Exception as e:
                logger.debug(f"[housing] Card parse error: {e}")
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

        price_lakh, area_sqft = None, None
        for line in lines:
            if price_lakh is None:
                price_lakh = self.parse_price_lakh(line)
            if area_sqft is None:
                area_sqft = self.parse_area_sqft(line)

        bhk = self.parse_bhk(text)
        prop_type = self.detect_property_type(text)

        possession = None
        m = re.search(r"(ready|possession[:\s]+\w+ ?\d{4}|\w+ \d{4})", text, re.I)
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
