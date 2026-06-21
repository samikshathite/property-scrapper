from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
import hashlib


@dataclass
class Property:
    source: str                          # "99acres" | "nobroker" | "housing" | "google_ad" | "meta_ad"
    source_id: str                       # Unique ID on source platform
    url: str                             # Direct listing URL
    title: str                           # Property heading
    price_lakh: Optional[float] = None  # Price in lakhs INR
    area_sqft: Optional[float] = None   # Carpet/super built-up area
    bhk: Optional[int] = None
    locality: Optional[str] = None
    city: str = "Thane"
    property_type: str = "unknown"       # "ready_to_move" | "under_construction" | "unknown"
    possession: Optional[str] = None    # Free-text e.g. "Dec 2026" or "Ready"
    developer: Optional[str] = None
    image_url: Optional[str] = None
    description: Optional[str] = None
    floor: Optional[str] = None
    amenities: list[str] = field(default_factory=list)
    scraped_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def unique_key(self) -> str:
        return f"{self.source}::{self.source_id}"

    @property
    def price_display(self) -> str:
        if self.price_lakh is None:
            return "Price on request"
        if self.price_lakh >= 100:
            return f"₹{self.price_lakh / 100:.2f} Cr"
        return f"₹{self.price_lakh:.1f} L"

    @property
    def area_display(self) -> str:
        if self.area_sqft is None:
            return "Area N/A"
        return f"{int(self.area_sqft)} sq.ft."

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "source_id": self.source_id,
            "url": self.url,
            "title": self.title,
            "price_lakh": self.price_lakh,
            "area_sqft": self.area_sqft,
            "bhk": self.bhk,
            "locality": self.locality,
            "city": self.city,
            "property_type": self.property_type,
            "possession": self.possession,
            "developer": self.developer,
            "image_url": self.image_url,
            "description": self.description,
            "floor": self.floor,
            "amenities": ",".join(self.amenities),
        }


@dataclass
class PropertyChange:
    """Wraps a property with its change status for email digest."""
    property: Property
    status: str          # "new" | "price_drop" | "price_rise" | "status_change"
    old_price_lakh: Optional[float] = None
    old_property_type: Optional[str] = None

    @property
    def change_label(self) -> str:
        if self.status == "new":
            return "NEW"
        if self.status == "price_drop":
            diff = (self.old_price_lakh or 0) - (self.property.price_lakh or 0)
            return f"PRICE DROP ▼ ₹{diff:.1f}L"
        if self.status == "price_rise":
            diff = (self.property.price_lakh or 0) - (self.old_price_lakh or 0)
            return f"PRICE RISE ▲ ₹{diff:.1f}L"
        if self.status == "status_change":
            return f"STATUS: {self.old_property_type} → {self.property.property_type}"
        return self.status.upper()
