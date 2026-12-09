import os
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from contextlib import contextmanager

DEFAULTS=dict(seat_price=490,first_seat_price=290,group_min=3,group_max=6,group_target=5,priority_bonus=.3,age_spread=7,interest_weight=.6,cutoff_hours=52,publish_hours=48,pay_window_hours=12,reveal_hours=24,reminder_hours=3,feedback_next_day_hour=11,feedback_hours=14,priority_days=14,help_contact="",max_open_requests=2,auto_suspend_reports=3)
@contextmanager
def db():
    with psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row) as conn:
        yield conn

def settings(c):
    return DEFAULTS | {r['key']:r['value'] for r in c.execute('SELECT * FROM settings')}

def init():
    with db() as c:
        c.execute('SELECT pg_advisory_xact_lock(9011)')
        c.execute(open('app/schema.sql').read())
