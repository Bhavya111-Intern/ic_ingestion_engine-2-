"""
database.py
===========
SQLite database manager for the IC ingestion engine.
"""

import sqlite3
import json
import os
import sys
import logging
from typing import Optional, List
from config import Config
from models import SupplierPartResult, SubstitutePartResult, ApiResponse

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages all SQLite operations for the ingestion engine."""

    def __init__(self, db_path: str = None):
        self.db_path = db_path or Config.DB_PATH
        self.conn: Optional[sqlite3.Connection] = None

    def connect(self) -> sqlite3.Connection:
        """Open a connection with foreign keys enabled."""
        self.conn = sqlite3.connect(self.db_path)
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.execute("PRAGMA journal_mode = WAL;")
        self.conn.row_factory = sqlite3.Row
        logger.info("Connected to database: %s", self.db_path)
        return self.conn

    def close(self):
        """Close the database connection."""
        if self.conn:
            self.conn.close()
            self.conn = None
            logger.info("Database connection closed.")

    def initialize_schema(self, schema_file: str = None):
        """Create all tables from the schema SQL file."""
        schema_file = schema_file or Config.SCHEMA_FILE
        if not os.path.exists(schema_file):
            logger.error("Schema file not found: %s", schema_file)
            sys.exit(1)

        with open(schema_file, "r", encoding="utf-8") as f:
            schema_sql = f.read()

        self.conn.executescript(schema_sql)
        self.conn.commit()
        logger.info("Schema applied from: %s", schema_file)

    # -----------------------------------------------------------------
    # ic_master operations
    # -----------------------------------------------------------------
    def upsert_ic_master(self, part_number: str, manufacturer: str,
                         category: str, datasheet_url: str = None,
                         description: str = None) -> int:
        """Insert or update an ic_master record. Returns the row id."""
        cursor = self.conn.cursor()

        cursor.execute(
            "SELECT id FROM ic_master WHERE part_number = ?",
            (part_number,)
        )
        row = cursor.fetchone()

        if row:
            master_id = row["id"]
            cursor.execute(
                """
                UPDATE ic_master
                SET manufacturer = COALESCE(?, manufacturer),
                    category = COALESCE(?, category),
                    datasheet_url = COALESCE(?, datasheet_url),
                    description = COALESCE(?, description)
                WHERE id = ?
                """,
                (manufacturer, category, datasheet_url, description, master_id)
            )
            logger.info("Updated ic_master id=%d for %s", master_id, part_number)
        else:
            cursor.execute(
                """
                INSERT INTO ic_master
                    (part_number, manufacturer, category, datasheet_url, description)
                VALUES (?, ?, ?, ?, ?)
                """,
                (part_number, manufacturer, category, datasheet_url, description)
            )
            master_id = cursor.lastrowid
            logger.info("Inserted ic_master id=%d for %s", master_id, part_number)

        self.conn.commit()
        return master_id

    # -----------------------------------------------------------------
    # api_raw_data operations
    # -----------------------------------------------------------------
    def store_raw_response(self, part_number_query: str,
                           api_response: ApiResponse) -> int:
        """Store a raw API response in api_raw_data."""
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO api_raw_data
                (part_number_query, api_source, endpoint_url,
                 http_status_code, response_json, response_time_ms,
                 is_error, error_message)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                part_number_query,
                api_response.api_source,
                api_response.endpoint_url,
                api_response.http_status_code,
                api_response.response_json,
                api_response.response_time_ms,
                1 if api_response.is_error else 0,
                api_response.error_message,
            )
        )
        self.conn.commit()
        raw_id = cursor.lastrowid
        logger.debug("Stored raw API response id=%d from %s",
                      raw_id, api_response.api_source)
        return raw_id

    # -----------------------------------------------------------------
    # supplier_parts operations
    # -----------------------------------------------------------------
    def store_supplier_part(self, ic_master_id: Optional[int],
                            part: SupplierPartResult) -> int:
        """Store a normalized supplier part record."""
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO supplier_parts
                (ic_master_id, api_source, supplier_part_number,
                 manufacturer, manufacturer_part_number, description,
                 datasheet_url, product_url, unit_price,
                 quantity_available, product_category, lifecycle_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ic_master_id,
                part.api_source,
                part.supplier_part_number,
                part.manufacturer,
                part.manufacturer_part_number,
                part.description,
                part.datasheet_url,
                part.product_url,
                part.unit_price,
                part.quantity_available,
                part.product_category,
                part.lifecycle_status,
            )
        )
        self.conn.commit()
        return cursor.lastrowid

    # -----------------------------------------------------------------
    # substitute_parts operations
    # -----------------------------------------------------------------
    def store_substitute_part(self, ic_master_id: Optional[int],
                              sub: SubstitutePartResult) -> int:
        """Store a substitute/replacement part record."""
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO substitute_parts
                (ic_master_id, source_part_number, substitute_part_number,
                 substitute_manufacturer, api_source, description,
                 datasheet_url, product_url, unit_price, quantity_available)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ic_master_id,
                sub.source_part_number,
                sub.substitute_part_number,
                sub.substitute_manufacturer,
                sub.api_source,
                sub.description,
                sub.datasheet_url,
                sub.product_url,
                sub.unit_price,
                sub.quantity_available,
            )
        )
        self.conn.commit()
        return cursor.lastrowid

    # -----------------------------------------------------------------
    # datasheets operations
    # -----------------------------------------------------------------
    def store_datasheet(self, ic_master_id: Optional[int],
                        part_number: str, datasheet_url: str,
                        api_source: str):
        """Store a datasheet URL (ignores duplicates)."""
        if not datasheet_url:
            return
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                """
                INSERT OR IGNORE INTO datasheets
                    (ic_master_id, part_number, datasheet_url, api_source)
                VALUES (?, ?, ?, ?)
                """,
                (ic_master_id, part_number, datasheet_url, api_source)
            )
            self.conn.commit()
        except sqlite3.IntegrityError:
            logger.debug("Datasheet URL already exists for %s", part_number)

    # -----------------------------------------------------------------
    # api_error_log operations
    # -----------------------------------------------------------------
    def log_api_error(self, api_source: str, endpoint_url: str,
                      http_status_code: int, error_type: str,
                      error_message: str, retry_count: int = 0,
                      part_number_query: str = None):
        """Log an API error or rate-limit event."""
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO api_error_log
                (api_source, endpoint_url, http_status_code, error_type,
                 error_message, retry_count, part_number_query)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                api_source,
                endpoint_url,
                http_status_code,
                error_type,
                error_message,
                retry_count,
                part_number_query,
            )
        )
        self.conn.commit()
        logger.warning("API error logged: [%s] %s — %s",
                        api_source, error_type, error_message)