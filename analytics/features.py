"""Read lowercase PostgreSQL identifiers while preserving analysis column names."""
import pandas as pd
from sqlalchemy import text

from warehouse.connection import SCHEMA


def build_features(engine):
    """Aggregate county mean, sample standard deviation and observation count."""
    query = text(f'''
        SELECT w.namakabupaten AS "Kabupaten", f.harga AS "Harga"
        FROM {SCHEMA}.fact_harga f
        JOIN {SCHEMA}.dim_wilayah w ON f.wilayahkey = w.wilayahkey
    ''')
    with engine.connect() as connection:
        data = pd.read_sql(query, connection)
    return data.groupby("Kabupaten")["Harga"].agg(
        Mean_Harga="mean", Std_Harga="std", N_Observasi="count"
    ).reset_index()
