"""Card transaction files dropped by 'our bank's' core system -> bronze.card_transactions.

Picks up every new CSV in data/landing/transactions/. Each file loads exactly once,
unless you ask for a reload:  python ingestion/ingest_transactions.py transactions_2025-03-01.csv
"""
import glob
import os
import sys

from common import BATCH_ID, LANDING_DIR, already_loaded, connect, log_run

SOURCE = "card_txns"
FOLDER = os.path.join(LANDING_DIR, "transactions")

# The data contract agreed with the core-banking team.
EXPECTED_COLUMNS = ["transaction_id", "account_id", "transaction_ts", "amount", "currency",
                    "merchant_name", "merchant_category", "channel", "status", "country"]


class SchemaDriftError(Exception):
    pass


def load_file(con, path):
    file_name = os.path.basename(path)
    cols = [r[0] for r in con.execute(
        f"DESCRIBE SELECT * FROM read_csv('{path}', header=true, all_varchar=true)").fetchall()]
    if cols != EXPECTED_COLUMNS:
        missing = sorted(set(EXPECTED_COLUMNS) - set(cols))
        extra = sorted(set(cols) - set(EXPECTED_COLUMNS))
        raise SchemaDriftError(f"missing={missing} extra={extra}")
    source_rows = con.execute(
        f"SELECT count(*) FROM read_csv('{path}', header=true, all_varchar=true)").fetchone()[0]
    con.execute("BEGIN TRANSACTION")
    try:
        con.execute(f"""
            CREATE TABLE IF NOT EXISTS bronze.card_transactions AS
            SELECT *, ''::VARCHAR AS _source_file, ''::VARCHAR AS _batch_id,
                   now()::TIMESTAMP AS _loaded_at
            FROM read_csv('{path}', header=true, all_varchar=true) LIMIT 0""")
        con.execute("DELETE FROM bronze.card_transactions WHERE _source_file = ?", [file_name])
        con.execute(f"""
            INSERT INTO bronze.card_transactions BY NAME
            SELECT *, '{file_name}' AS _source_file, '{BATCH_ID}' AS _batch_id,
                   now()::TIMESTAMP AS _loaded_at
            FROM read_csv('{path}', header=true, all_varchar=true)""")
        loaded = con.execute("SELECT count(*) FROM bronze.card_transactions "
                             "WHERE _source_file = ?", [file_name]).fetchone()[0]
        if loaded != source_rows:
            raise ValueError(f"row count mismatch: file={source_rows} bronze={loaded}")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return source_rows, loaded


def main(reload_files=()):
    con = connect()
    failures = 0
    for path in sorted(glob.glob(os.path.join(FOLDER, "*.csv"))):
        file_name = os.path.basename(path)
        if already_loaded(con, SOURCE, file_name) and file_name not in reload_files:
            continue
        try:
            src, loaded = load_file(con, path)
            log_run(con, SOURCE, file_name, "success", src, loaded)
        except Exception as err:
            failures += 1
            log_run(con, SOURCE, file_name, "failed", message=f"{type(err).__name__}: {err}")
    return failures


if __name__ == "__main__":
    sys.exit(1 if main(reload_files=sys.argv[1:]) else 0)