"""Run one SQL query against the local database and print the result as a table.

Usage:  python tools/query.py "SELECT * FROM ops.ingestion_log"
"""
import sys

import duckdb

con = duckdb.connect("data/bank_platform.duckdb", read_only=True)
con.sql(sys.argv[1]).show(max_width=200)