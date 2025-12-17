"""
DuckDB Schema for Telecom Billing

DuckDB is perfect for this use case because:
- Handles analytical queries (SUM, GROUP BY) extremely fast
- In-process - no server to manage
- Can query Parquet/CSV files directly
- Perfect for 60k+ row datasets
"""

import duckdb
from pathlib import Path
from typing import Optional

# Default database path
DEFAULT_DB_PATH = Path(__file__).parent.parent.parent / "data" / "billing.duckdb"


def get_connection(db_path: Optional[Path] = None) -> duckdb.DuckDBPyConnection:
    """Get a DuckDB connection."""
    path = db_path or DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path))


def init_database(db_path: Optional[Path] = None) -> duckdb.DuckDBPyConnection:
    """
    Initialize the DuckDB database with all required tables.

    Tables:
    - cdr_records: Raw Call Detail Records from Vitelity/SkySwitch
    - billing_periods: Track billing cycles
    - clients: Client information and custom rates
    - rated_records: CDRs with billing calculations applied
    - invoices: Generated invoices
    """
    conn = get_connection(db_path)

    # ==========================================================================
    # CDR_RECORDS: Raw call detail records
    # ==========================================================================
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cdr_records (
            id VARCHAR PRIMARY KEY,
            source VARCHAR NOT NULL,              -- 'vitelity' or 'skyswitch'
            import_batch_id VARCHAR NOT NULL,     -- Track which import batch

            -- Call identifiers
            call_id VARCHAR,
            account_code VARCHAR,
            client_id VARCHAR,

            -- Timestamps
            call_datetime TIMESTAMP NOT NULL,
            billing_period VARCHAR NOT NULL,      -- 'YYYY-MM' format

            -- Call details
            source_number VARCHAR NOT NULL,       -- Calling number (ANI)
            destination_number VARCHAR NOT NULL,  -- Called number (DNIS)
            duration_seconds INTEGER NOT NULL,    -- Total call duration
            billable_seconds INTEGER NOT NULL,    -- Billable duration

            -- Jurisdiction classification
            source_state VARCHAR(2),              -- State of originating number
            destination_state VARCHAR(2),         -- State of terminating number
            jurisdiction VARCHAR NOT NULL,        -- 'interstate', 'intrastate', 'international', 'toll_free'

            -- Call disposition
            disposition VARCHAR,                  -- 'ANSWERED', 'NO ANSWER', etc.
            call_type VARCHAR,                    -- 'inbound', 'outbound'

            -- Raw data preservation
            raw_data JSON,                        -- Original CDR record for audit

            -- Metadata
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ==========================================================================
    # BILLING_PERIODS: Track billing cycles
    # ==========================================================================
    conn.execute("""
        CREATE TABLE IF NOT EXISTS billing_periods (
            period VARCHAR PRIMARY KEY,           -- 'YYYY-MM' format
            start_date DATE NOT NULL,
            end_date DATE NOT NULL,
            status VARCHAR DEFAULT 'open',        -- 'open', 'closed', 'invoiced'
            closed_at TIMESTAMP,
            notes TEXT
        )
    """)

    # ==========================================================================
    # CLIENTS: Client configurations
    # ==========================================================================
    conn.execute("""
        CREATE TABLE IF NOT EXISTS clients (
            id VARCHAR PRIMARY KEY,
            name VARCHAR NOT NULL,
            account_id VARCHAR UNIQUE NOT NULL,

            -- Custom rates (JSON for flexibility)
            custom_rates JSON,

            -- Billing rules
            minimum_monthly_charge DECIMAL(10, 2) DEFAULT 0,
            volume_discount_tiers JSON,
            ratio_rules JSON,

            -- Contact
            billing_email VARCHAR,
            billing_address TEXT,

            -- Status
            active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ==========================================================================
    # RATED_RECORDS: CDRs with billing calculations
    # ==========================================================================
    conn.execute("""
        CREATE TABLE IF NOT EXISTS rated_records (
            id VARCHAR PRIMARY KEY,
            cdr_id VARCHAR NOT NULL REFERENCES cdr_records(id),
            client_id VARCHAR NOT NULL,
            billing_period VARCHAR NOT NULL,

            -- Duration
            billable_minutes DECIMAL(10, 4) NOT NULL,

            -- Rate applied
            jurisdiction VARCHAR NOT NULL,
            rate_per_minute DECIMAL(10, 6) NOT NULL,

            -- Calculated charges
            base_charge DECIMAL(10, 4) NOT NULL,
            adjustments DECIMAL(10, 4) DEFAULT 0,
            final_charge DECIMAL(10, 4) NOT NULL,

            -- Audit trail
            rate_source VARCHAR,                  -- 'default', 'client_override', etc.
            calculation_notes TEXT,

            rated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ==========================================================================
    # INVOICES: Generated invoices
    # ==========================================================================
    conn.execute("""
        CREATE TABLE IF NOT EXISTS invoices (
            id VARCHAR PRIMARY KEY,
            client_id VARCHAR NOT NULL,
            billing_period VARCHAR NOT NULL,
            invoice_number VARCHAR UNIQUE NOT NULL,
            invoice_date DATE NOT NULL,

            -- Summary
            total_calls INTEGER NOT NULL,
            total_minutes DECIMAL(12, 2) NOT NULL,

            -- Jurisdiction breakdown
            interstate_minutes DECIMAL(12, 2) NOT NULL,
            intrastate_minutes DECIMAL(12, 2) NOT NULL,
            international_minutes DECIMAL(12, 2) DEFAULT 0,
            toll_free_minutes DECIMAL(12, 2) DEFAULT 0,

            -- The key ratio your client needs
            interstate_ratio DECIMAL(5, 4) NOT NULL,
            intrastate_ratio DECIMAL(5, 4) NOT NULL,

            -- Charges
            interstate_charges DECIMAL(12, 2) NOT NULL,
            intrastate_charges DECIMAL(12, 2) NOT NULL,
            international_charges DECIMAL(12, 2) DEFAULT 0,
            toll_free_charges DECIMAL(12, 2) DEFAULT 0,

            subtotal DECIMAL(12, 2) NOT NULL,
            adjustments DECIMAL(12, 2) DEFAULT 0,
            taxes DECIMAL(12, 2) DEFAULT 0,
            total DECIMAL(12, 2) NOT NULL,

            -- Status
            status VARCHAR DEFAULT 'draft',       -- 'draft', 'sent', 'paid'
            sent_at TIMESTAMP,
            paid_at TIMESTAMP,

            -- Metadata
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            notes TEXT
        )
    """)

    # ==========================================================================
    # INDEXES for fast queries
    # ==========================================================================
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_cdr_period
        ON cdr_records(billing_period)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_cdr_client
        ON cdr_records(client_id)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_cdr_jurisdiction
        ON cdr_records(jurisdiction)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_rated_period
        ON rated_records(billing_period)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_rated_client
        ON rated_records(client_id)
    """)

    return conn
