from alembic import context

from app.db import engine


def migrate(connection):
    context.configure(connection=connection, transactional_ddl=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Offline migration is not supported")
else:
    existing = context.config.attributes.get("connection")
    if existing is not None:
        migrate(existing)
    else:
        with engine().begin() as connection:
            migrate(connection)
