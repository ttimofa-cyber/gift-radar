import asyncio
from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine
from giftradar.config import get_settings
from giftradar.db.models import Base

target_metadata = Base.metadata


def _run(conn):
    context.configure(connection=conn, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def _main():
    eng = create_async_engine(get_settings().DATABASE_URL)
    async with eng.connect() as conn:
        await conn.run_sync(_run)
    await eng.dispose()


asyncio.run(_main())
