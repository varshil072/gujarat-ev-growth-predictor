import os
from pathlib import Path
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text

DB_PATH = Path(__file__).parent / "data" / "ev_registrations.db"


def _get_database_url():
    """Return cloud PostgreSQL URL if configured in secrets/env, else local SQLite."""
    url = None
    try:
        if "DATABASE_URL" in st.secrets:
            url = st.secrets["DATABASE_URL"]
    except Exception:
        pass
    if not url:
        url = os.environ.get("DATABASE_URL")

    if url:
        # SQLAlchemy 2.0 requires postgresql:// instead of postgres://
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        return url, "Cloud PostgreSQL"

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{DB_PATH.as_posix()}", "Local SQLite"


@st.cache_resource
def get_engine():
    url, backend = _get_database_url()
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    init_db(engine, is_postgres=not url.startswith("sqlite"))
    return engine, backend


def init_db(engine, is_postgres=False):
    if is_postgres:
        ddl = """
            CREATE TABLE IF NOT EXISTS registrations (
                id SERIAL PRIMARY KEY,
                month TEXT NOT NULL,
                registrations INTEGER NOT NULL CHECK(registrations >= 0),
                vehicle_category TEXT NOT NULL DEFAULT 'All categories',
                source TEXT NOT NULL DEFAULT 'Manual entry',
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(month, vehicle_category)
            )
        """
    else:
        ddl = """
            CREATE TABLE IF NOT EXISTS registrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                month TEXT NOT NULL,
                registrations INTEGER NOT NULL CHECK(registrations >= 0),
                vehicle_category TEXT NOT NULL DEFAULT 'All categories',
                source TEXT NOT NULL DEFAULT 'Manual entry',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(month, vehicle_category)
            )
        """
    with engine.begin() as conn:
        conn.execute(text(ddl))


def get_backend_name():
    _, backend = get_engine()
    return backend


def get_records():
    engine, _ = get_engine()
    query = (
        "SELECT id, month, registrations, vehicle_category, source, updated_at "
        "FROM registrations ORDER BY month, vehicle_category"
    )
    with engine.connect() as conn:
        return pd.read_sql_query(text(query), conn)


def save_records(df, source="CSV upload"):
    required = {"date", "registrations"}
    if not required.issubset({c.lower() for c in df.columns}):
        raise ValueError("CSV must contain 'date' and 'registrations' columns.")

    cols = {c.lower(): c for c in df.columns}
    date_col, value_col = cols["date"], cols["registrations"]
    cat_col = cols.get("vehicle_category")

    rows = []
    for _, row in df.iterrows():
        month = pd.to_datetime(row[date_col], errors="coerce")
        value = pd.to_numeric(row[value_col], errors="coerce")
        if pd.isna(month) or pd.isna(value) or value < 0:
            continue
        category = (
            str(row[cat_col]).strip()
            if cat_col and pd.notna(row[cat_col]) and str(row[cat_col]).strip()
            else "All categories"
        )
        rows.append(
            {
                "month": month.to_period("M").strftime("%Y-%m-01"),
                "registrations": int(round(value)),
                "vehicle_category": category,
                "source": source,
            }
        )

    if not rows:
        raise ValueError("No valid records found in the uploaded data.")

    upsert_sql = text(
        """
        INSERT INTO registrations (month, registrations, vehicle_category, source)
        VALUES (:month, :registrations, :vehicle_category, :source)
        ON CONFLICT(month, vehicle_category) DO UPDATE SET
            registrations = excluded.registrations,
            source = excluded.source,
            updated_at = CURRENT_TIMESTAMP
        """
    )
    engine, _ = get_engine()
    with engine.begin() as conn:
        conn.execute(upsert_sql, rows)
    return len(rows)


def add_record(month, registrations, category):
    month_text = pd.to_datetime(month).to_period("M").strftime("%Y-%m-01")
    upsert_sql = text(
        """
        INSERT INTO registrations (month, registrations, vehicle_category, source)
        VALUES (:month, :registrations, :vehicle_category, 'Manual entry')
        ON CONFLICT(month, vehicle_category) DO UPDATE SET
            registrations = excluded.registrations,
            source = 'Manual entry',
            updated_at = CURRENT_TIMESTAMP
        """
    )
    engine, _ = get_engine()
    with engine.begin() as conn:
        conn.execute(
            upsert_sql,
            {
                "month": month_text,
                "registrations": int(registrations),
                "vehicle_category": category,
            },
        )


def update_record(record_id, month, registrations, category):
    month_text = pd.to_datetime(month).to_period("M").strftime("%Y-%m-01")
    sql = text(
        """
        UPDATE registrations
        SET month = :month,
            registrations = :registrations,
            vehicle_category = :vehicle_category,
            source = 'Manual edit',
            updated_at = CURRENT_TIMESTAMP
        WHERE id = :id
        """
    )
    engine, _ = get_engine()
    with engine.begin() as conn:
        conn.execute(
            sql,
            {
                "month": month_text,
                "registrations": int(registrations),
                "vehicle_category": category,
                "id": int(record_id),
            },
        )


def delete_record(record_id):
    engine, _ = get_engine()
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM registrations WHERE id = :id"), {"id": int(record_id)})


def clear_records():
    engine, _ = get_engine()
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM registrations"))
