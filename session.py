from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from giftradar.config import get_settings

_engine = None
_maker = None


def engine():
    global _engine, _maker
    if _engine is None:
        _engine = create_async_engine(get_settings().DATABASE_URL, pool_pre_ping=True)
        _maker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def session() -> AsyncSession:
    engine()
    return _maker()
