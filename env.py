from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config
import asyncio
from giftradar.config import get_settings
from giftradar.db.models import Base

target_metadata = Base.metadata

def run_migrations_offline():
    context.configure(url=get_settings().DATABASE_URL.replace("+asyncpg", ""),
                      target_metadata=target_metadata, literal_binds=True,
                      dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()

def do_run_migrations(connection):
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()

async def run_migrations_online():
    cfg = context.config
    cfg.set_main_option("sqlalchemy.url", get_settings().DATABASE_URL)
    connectable = async_engine_from_config(
        cfg.get_section(cfg.config_ini_section), prefix="sqlalchemy.",
        poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()

if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
