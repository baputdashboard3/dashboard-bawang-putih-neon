"""Lazy, credential-safe PostgreSQL connections for the isolated warehouse."""
import os
import re
from urllib.parse import unquote

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

SCHEMA = "bawang_putih_dashboard"
_CONFIG_ERROR = (
    "Configure a valid PostgreSQL DATABASE_URL in the environment or at the root "
    "of Streamlit secrets. The URL is not displayed for security."
)


def _normalize_database_url(database_url):
    """Validate without ever including the supplied URL in an exception."""
    try:
        if not isinstance(database_url, str) or not database_url:
            raise ValueError
        if (
            re.search(r"\s", database_url)
            or "#" in database_url
            or re.search(r"%(?![0-9a-fA-F]{2})", database_url)
            or database_url.count("://") != 1
            or not database_url.startswith(
                ("postgresql://", "postgres://", "postgresql+psycopg2://")
            )
        ):
            raise ValueError
        authority = database_url.split("://", 1)[1].split("/", 1)[0]
        if authority.count("@") > 1:
            raise ValueError
        url = make_url(database_url)
        if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg2"}:
            raise ValueError
        if not url.host or not url.database or "/" in url.database:
            raise ValueError
        if url.port is not None and not 1 <= url.port <= 65535:
            raise ValueError
        if any(ord(char) < 32 for char in unquote(database_url)):
            raise ValueError
        sslmode = url.query.get("sslmode", "require")
        if sslmode not in ("require", "verify-ca", "verify-full"):
            raise ValueError
        # Never allow a URL parameter to select another schema or target.
        if set(url.query) & {"options", "search_path", "host", "hostaddr", "port", "dbname", "service"}:
            raise ValueError
        url = url.set(drivername="postgresql+psycopg2")
        return url.update_query_dict({"sslmode": sslmode}).render_as_string(hide_password=False)
    except Exception:
        # Parsing errors can contain the raw URL/password. Do not chain them.
        raise ValueError(_CONFIG_ERROR) from None


def get_database_url():
    """Read environment first, then root Streamlit secrets, only when called."""
    database_url = os.environ.get("DATABASE_URL")
    if database_url is None:
        try:
            import streamlit as st
            from streamlit.errors import StreamlitSecretNotFoundError
        except ImportError:
            raise ValueError(_CONFIG_ERROR) from None
        try:
            database_url = st.secrets.get("DATABASE_URL")
        except (FileNotFoundError, KeyError, StreamlitSecretNotFoundError):
            raise ValueError(_CONFIG_ERROR) from None
    return _normalize_database_url(database_url)


def create_db_engine(database_url=None):
    """Build an engine without connecting; every connection uses our schema."""
    url = get_database_url() if database_url is None else _normalize_database_url(database_url)
    # Neon pooler menolak startup parameter options=search_path.
    # Semua schema dikualifikasi eksplisit oleh metadata dan query runtime.
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)
