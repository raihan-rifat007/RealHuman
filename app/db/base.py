from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

                                                                                 
_dsn = settings.db_dsn.replace("@localhost:", "@127.0.0.1:").replace("@localhost/", "@127.0.0.1/")

engine = create_async_engine(_dsn, pool_size=10, max_overflow=20)

async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
