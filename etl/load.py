"""Antarmuka load ke warehouse."""
from warehouse.loader import load_warehouse

# Wrapper ETL yang meneruskan hasil transformasi ke loader warehouse.
def load(harga, jisdor, *, confirm_schema=None):
    """Refuse writes unless the caller explicitly confirms the dedicated schema."""
    return load_warehouse(harga, jisdor, confirm_schema=confirm_schema)
