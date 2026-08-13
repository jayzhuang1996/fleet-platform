"""
load_data.py — NYC Taxi raw data loader

Reads Jan 2024 yellow taxi data from NYC TLC's public URL and loads it
into taxi_raw.yellow_tripdata in Supabase.

Run once:
    python load_data.py

Why COPY instead of INSERT:
    Postgres has a COPY command designed for bulk loading. It streams data
    directly into the table instead of sending thousands of INSERT statements.
    Much faster and doesn't hit session pooler timeouts.
"""

import os
from io import StringIO

import pandas as pd
import psycopg2
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

host = os.environ["SUPABASE_DB_HOST"]
user = os.environ["SUPABASE_DB_USER"]
password = os.environ["SUPABASE_DB_PASSWORD"]
DATABASE_URL = f"postgresql://{user}:{password}@{host}:5432/postgres"

SOURCE_URL = (
    "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet"
)
TARGET_SCHEMA = "taxi_raw"
TARGET_TABLE = "yellow_tripdata"


def download_data():
    print(f"Downloading {SOURCE_URL} ...")
    df = pd.read_parquet(SOURCE_URL)
    df = df.head(200_000)
    print(f"Downloaded. Rows: {len(df):,}  Columns: {len(df.columns)}")
    return df


def create_table_structure(df, engine):
    """Create the table with correct column types by loading 0 rows via pandas.
    pandas infers the types from the DataFrame — we get the CREATE TABLE for free."""
    print("Creating table structure ...")
    df.head(0).to_sql(
        name=TARGET_TABLE,
        con=engine,
        schema=TARGET_SCHEMA,
        if_exists="replace",
        index=False,
    )
    print(f"Table {TARGET_SCHEMA}.{TARGET_TABLE} created.")


def copy_data(df):
    """Stream all rows into Postgres using COPY FROM STDIN.
    COPY is Postgres's bulk load protocol — far faster than INSERT for large datasets."""
    print(f"Streaming {len(df):,} rows via COPY ...")

    conn = psycopg2.connect(
        host=host, port=5432, database="postgres", user=user, password=password
    )

    buffer = StringIO()
    df.to_csv(buffer, index=False, header=False)
    buffer.seek(0)

    with conn.cursor() as cur:
        cur.copy_expert(
            f"COPY {TARGET_SCHEMA}.{TARGET_TABLE} FROM STDIN WITH (FORMAT CSV, NULL '')",
            buffer,
        )
    conn.commit()
    conn.close()
    print(f"Done. {len(df):,} rows loaded.")


if __name__ == "__main__":
    df = download_data()

    engine = create_engine(DATABASE_URL)
    create_schema = text(f"CREATE SCHEMA IF NOT EXISTS {TARGET_SCHEMA}")
    with engine.connect() as conn:
        conn.execute(create_schema)
        conn.commit()

    create_table_structure(df, engine)
    engine.dispose()

    copy_data(df)
