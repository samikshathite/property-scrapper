from __future__ import annotations
import logging
import re
from ..models.property import Property

logger = logging.getLogger(__name__)


class PreferenceFilter:
    """
    Applies user preferences to a list of scraped properties.
    Returns only properties that match all configured criteria.
    """

    def __init__(self, prefs: dict):
        s = prefs.get("search", {})
        self.localities: list[str] = [l.lower() for l in s.get("localities", [])]
        self.exclude_localities: list[str] = [l.lower() for l in s.get("exclude_localities", [])]
        self.budget_min: float = s.get("budget", {}).get("min", 0)
        self.budget_max: float = s.get("budget", {}).get("max", float("inf"))
        self.area_min: float = s.get("area_sqft", {}).get("min", 0)
        self.area_max: float = s.get("area_sqft", {}).get("max", float("inf"))
        self.bhk_filter: list[int] = s.get("bhk", [])
        raw_type = s.get("property_type", "both").lower()
        self.property_type: str = raw_type  # "ready_to_move" | "under_construction" | "both"
        self.possession_by_year: int = s.get("possession_by_year", 2099)

    def match(self, prop: Property) -> tuple[bool, str]:
        """
        Returns (True, "") if the property matches all criteria,
        or (False, reason) explaining the first failing check.
        """
        # 1. Locality must be in the allowed list (if we have one)
        if self.localities:
            prop_loc = (prop.locality or "").lower()
            if not any(loc in prop_loc or prop_loc in loc for loc in self.localities):
                return False, f"locality '{prop.locality}' not in target list"

        # 2. Exclude locations (e.g. Ghodbunder Road)
        prop_loc_l = (prop.locality or "").lower()
        prop_title_l = (prop.title or "").lower()
        prop_desc_l = (prop.description or "").lower()
        combined = f"{prop_loc_l} {prop_title_l} {prop_desc_l}"
        for excl in self.exclude_localities:
            if excl in combined:
                return False, f"matches excluded locality '{excl}'"

        # 3. Budget filter (only if price is known)
        if prop.price_lakh is not None:
            if prop.price_lakh < self.budget_min:
                return False, f"price ₹{prop.price_lakh}L below min ₹{self.budget_min}L"
            if prop.price_lakh > self.budget_max:
                return False, f"price ₹{prop.price_lakh}L above max ₹{self.budget_max}L"

        # 4. Area filter (only if area is known)
        if prop.area_sqft is not None:
            if prop.area_sqft < self.area_min:
                return False, f"area {prop.area_sqft}sqft below min {self.area_min}sqft"
            if prop.area_sqft > self.area_max:
                return False, f"area {prop.area_sqft}sqft above max {self.area_max}sqft"

        # 5. BHK filter (only if BHK is known and filter is set)
        if self.bhk_filter and prop.bhk is not None:
            if prop.bhk not in self.bhk_filter:
                return False, f"BHK {prop.bhk} not in {self.bhk_filter}"

        # 6. Property type filter
        if self.property_type != "both" and prop.property_type != "unknown":
            if prop.property_type != self.property_type:
                return False, f"type '{prop.property_type}' != required '{self.property_type}'"

        # 7. Possession year for under-construction properties
        if prop.property_type == "under_construction" and prop.possession:
            year_m = re.search(r"20(\d{2})", prop.possession)
            if year_m:
                possession_year = int("20" + year_m.group(1))
                if possession_year > self.possession_by_year:
                    return False, f"possession {possession_year} after limit {self.possession_by_year}"

        return True, ""

    def filter(self, properties: list[Property]) -> list[Property]:
        matched = []
        for prop in properties:
            ok, reason = self.match(prop)
            if ok:
                matched.append(prop)
            else:
                logger.debug(f"Filtered out [{prop.source}] {prop.title[:50]}: {reason}")
        logger.info(f"Filter: {len(matched)}/{len(properties)} properties matched preferences")
        return matched
