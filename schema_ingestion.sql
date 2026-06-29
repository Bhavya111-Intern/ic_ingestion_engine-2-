PRAGMA foreign_keys = ON;

-- ============================================================
-- MASTER TABLE
-- Covers all 11 IC categories [1]:
--   Power IC, Memory IC, Flash IC, Scalar IC, Audio IC,
--   USB IC, Sensor IC, Protection IC, MUX/Logic IC,
--   Ethernet IC, Opto IC
-- ============================================================
CREATE TABLE IF NOT EXISTS ic_master (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_number TEXT NOT NULL UNIQUE,
    manufacturer TEXT,
    category TEXT NOT NULL,
    datasheet_url TEXT,
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_ic_master_part_number ON ic_master(part_number);
CREATE INDEX IF NOT EXISTS idx_ic_master_manufacturer ON ic_master(manufacturer);
CREATE INDEX IF NOT EXISTS idx_ic_master_category ON ic_master(category);

-- ============================================================
-- RAW API RESPONSE STORAGE
-- No CHECK constraint on api_source — supports any plugin
-- ============================================================
CREATE TABLE IF NOT EXISTS api_raw_data (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    part_number_query TEXT NOT NULL,
    api_source TEXT NOT NULL,
    endpoint_url TEXT,
    http_status_code INTEGER,
    response_json TEXT,
    request_timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    response_time_ms REAL,
    is_error INTEGER DEFAULT 0,
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS idx_api_raw_part ON api_raw_data(part_number_query);
CREATE INDEX IF NOT EXISTS idx_api_raw_source ON api_raw_data(api_source);
CREATE INDEX IF NOT EXISTS idx_api_raw_timestamp ON api_raw_data(request_timestamp);

-- ============================================================
-- NORMALIZED SUPPLIER DATA
-- No CHECK constraint — accepts any plugin source
-- ============================================================
CREATE TABLE IF NOT EXISTS supplier_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ic_master_id INTEGER,
    api_source TEXT NOT NULL,
    supplier_part_number TEXT,
    manufacturer TEXT,
    manufacturer_part_number TEXT,
    description TEXT,
    datasheet_url TEXT,
    product_url TEXT,
    unit_price REAL,
    quantity_available INTEGER,
    product_category TEXT,
    lifecycle_status TEXT,
    retrieved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (ic_master_id) REFERENCES ic_master(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_supplier_parts_master ON supplier_parts(ic_master_id);
CREATE INDEX IF NOT EXISTS idx_supplier_parts_mpn ON supplier_parts(manufacturer_part_number);

-- ============================================================
-- SUBSTITUTE / REPLACEMENT PARTS
-- ============================================================
CREATE TABLE IF NOT EXISTS substitute_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ic_master_id INTEGER,
    source_part_number TEXT NOT NULL,
    substitute_part_number TEXT NOT NULL,
    substitute_manufacturer TEXT,
    api_source TEXT NOT NULL,
    description TEXT,
    datasheet_url TEXT,
    product_url TEXT,
    unit_price REAL,
    quantity_available INTEGER,
    retrieved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (ic_master_id) REFERENCES ic_master(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_sub_parts_source ON substitute_parts(source_part_number);
CREATE INDEX IF NOT EXISTS idx_sub_parts_sub ON substitute_parts(substitute_part_number);

-- ============================================================
-- DATASHEET URL COLLECTION
-- ============================================================
CREATE TABLE IF NOT EXISTS datasheets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ic_master_id INTEGER,
    part_number TEXT NOT NULL,
    datasheet_url TEXT NOT NULL,
    api_source TEXT,
    retrieved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(part_number, datasheet_url),
    FOREIGN KEY (ic_master_id) REFERENCES ic_master(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_datasheets_part ON datasheets(part_number);

-- ============================================================
-- API ERROR / RATE LIMIT LOG
-- ============================================================
CREATE TABLE IF NOT EXISTS api_error_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    api_source TEXT NOT NULL,
    endpoint_url TEXT,
    http_status_code INTEGER,
    error_type TEXT,
    error_message TEXT,
    retry_count INTEGER DEFAULT 0,
    part_number_query TEXT,
    occurred_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_error_log_source ON api_error_log(api_source);
CREATE INDEX IF NOT EXISTS idx_error_log_type ON api_error_log(error_type);