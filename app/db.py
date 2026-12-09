import os
from contextlib import contextmanager
from functools import lru_cache

from alembic import command
from alembic.config import Config
from psycopg.rows import dict_row
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

DEFAULTS = dict(
    seat_price=490,
    first_seat_price=290,
    group_min=3,
    group_max=6,
    group_target=5,
    priority_bonus=0.3,
    age_spread=7,
    interest_weight=0.6,
    cutoff_hours=52,
    publish_hours=48,
    pay_window_hours=12,
    reveal_hours=24,
    reminder_hours=3,
    feedback_next_day_hour=11,
    feedback_hours=14,
    priority_days=14,
    help_contact="",
    max_open_requests=2,
    schedule_days=42,
    visible_slots=12,
    auto_suspend_reports=3,
)


@lru_cache(maxsize=1)
def engine():
    if os.getenv("DB_HOST"):
        return create_engine(
            URL.create(
                "postgresql+psycopg",
                username="unswipe",
                password=os.environ["DB_PASSWORD"],
                host=os.environ["DB_HOST"],
                database="unswipe",
            ),
            pool_pre_ping=True,
        )
    url = os.environ["DATABASE_URL"].replace(
        "postgresql://", "postgresql+psycopg://", 1
    )
    return create_engine(url, pool_pre_ping=True)


@contextmanager
def db():
    connection = engine().raw_connection()
    c = connection.driver_connection
    c.row_factory = dict_row
    try:
        yield c
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        # SQLAlchemy expects positional rows for its own internal statements.
        from psycopg.rows import tuple_row

        c.row_factory = tuple_row
        connection.close()


def settings(c):
    return DEFAULTS | {
        r["key"]: r["value"] for r in c.execute("SELECT * FROM settings")
    }


def init():
    with engine().begin() as connection:
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(9011)")
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
