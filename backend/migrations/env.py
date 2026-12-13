from alembic import context
from sqlalchemy import create_engine

from app import models  # noqa: F401  (registers tables)
from app.config import settings
from app.db import Base

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    # the HNSW vector index is created by hand in 0001 (autogenerate cannot express it)
    if type_ == "index" and name in ("ix_rag_chunks_embedding", "ix_households_geog"):
        return False
    # PostGIS objects are managed by hand in 0003 (optional extension)
    if type_ == "table" and name == "spatial_ref_sys":
        return False
    if type_ == "column" and name == "geog" and getattr(getattr(obj, "table", None), "name", "") == "households":
        return False
    return True


def run_offline():
    context.configure(url=settings().database_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online():
    eng = create_engine(settings().database_url)
    with eng.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, compare_type=True, include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


run_offline() if context.is_offline_mode() else run_online()
