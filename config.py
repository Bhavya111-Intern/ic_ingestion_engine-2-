"""
config.py
=========
Configuration for API credentials and database settings.
All secrets should be loaded from environment variables in production.
"""

import os


class Config:
    """Central configuration loaded from environment variables."""

    # ---- Database ----
    DB_PATH = os.getenv("IC_DB_PATH", "ic_database.db")
    SCHEMA_FILE = os.getenv("IC_SCHEMA_FILE", "schema_ingestion.sql")

    # ---- DigiKey API (OAuth2) ----
    # Documentation: https://developer.digikey.com/products/product-information-v4/productsearch
    DIGIKEY_CLIENT_ID = os.getenv("DIGIKEY_CLIENT_ID", "")
    DIGIKEY_CLIENT_SECRET = os.getenv("DIGIKEY_CLIENT_SECRET", "")
    DIGIKEY_TOKEN_URL = "https://api.digikey.com/v1/oauth2/token"
    DIGIKEY_BASE_URL = "https://api.digikey.com/products/v4"
    DIGIKEY_REDIRECT_URI = os.getenv("DIGIKEY_REDIRECT_URI", "https://localhost/callback")

    # ---- Mouser API ----
    # Documentation: https://www.mouser.com/api-search/
    MOUSER_API_KEY = os.getenv("MOUSER_API_KEY", "")
    MOUSER_BASE_URL = "https://api.mouser.com/api/v2"

    # ---- Retry / Rate Limit ----
    MAX_RETRIES = 5
    INITIAL_BACKOFF_SECONDS = 1.0
    BACKOFF_MULTIPLIER = 2.0
    MAX_BACKOFF_SECONDS = 60.0
    REQUEST_TIMEOUT_SECONDS = 30

    # ---- Valid categories (from IC specification document) ----
    VALID_CATEGORIES = [
        "Power IC",
        "Memory IC",
        "Flash IC",
        "Scalar IC",
        "Audio IC",
        "USB IC",
        "Sensor IC",
        "Protection IC",
        "MUX / Logic IC",
        "Ethernet IC",
        "Opto IC",
    ]

    @classmethod
    def validate(cls):
        """Validate that required credentials are set."""
        errors = []
        if not cls.DIGIKEY_CLIENT_ID:
            errors.append("DIGIKEY_CLIENT_ID is not set")
        if not cls.DIGIKEY_CLIENT_SECRET:
            errors.append("DIGIKEY_CLIENT_SECRET is not set")
        if not cls.MOUSER_API_KEY:
            errors.append("MOUSER_API_KEY is not set")
        return errors