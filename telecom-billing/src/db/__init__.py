"""Database module for DuckDB-based CDR storage and analytics."""

from .schema import init_database, get_connection
from .queries import CDRQueries

__all__ = ["init_database", "get_connection", "CDRQueries"]
