"""
models.py
=========
Data classes for normalized API results.
"""

from dataclasses import dataclass, field
from typing import Optional, List


@dataclass
class SupplierPartResult:
    """Normalized part data from any supplier API."""
    api_source: str
    supplier_part_number: Optional[str] = None
    manufacturer: Optional[str] = None
    manufacturer_part_number: Optional[str] = None
    description: Optional[str] = None
    datasheet_url: Optional[str] = None
    product_url: Optional[str] = None
    unit_price: Optional[float] = None
    quantity_available: Optional[int] = None
    product_category: Optional[str] = None
    lifecycle_status: Optional[str] = None


@dataclass
class SubstitutePartResult:
    """Normalized substitute/replacement part data."""
    api_source: str
    source_part_number: str
    substitute_part_number: str
    substitute_manufacturer: Optional[str] = None
    description: Optional[str] = None
    datasheet_url: Optional[str] = None
    product_url: Optional[str] = None
    unit_price: Optional[float] = None
    quantity_available: Optional[int] = None


@dataclass
class ApiResponse:
    """Wraps a raw API response with metadata."""
    api_source: str
    endpoint_url: str
    http_status_code: int
    response_json: Optional[str] = None
    response_time_ms: float = 0.0
    is_error: bool = False
    error_message: Optional[str] = None
    parts: List[SupplierPartResult] = field(default_factory=list)
    substitutes: List[SubstitutePartResult] = field(default_factory=list)