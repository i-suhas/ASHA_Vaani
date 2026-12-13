from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

_engine = None
_Session: sessionmaker | None = None


class Base(DeclarativeBase):
    pass


def engine():
    global _engine, _Session
    if _engine is None:
        _engine = create_engine(settings().database_url, pool_pre_ping=True, pool_size=5, max_overflow=10, future=True)
        _Session = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def reset_engine():
    global _engine, _Session
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _Session = None


def session_factory() -> sessionmaker:
    engine()
    return _Session  # type: ignore[return-value]


def get_db() -> Iterator[Session]:
    s = session_factory()()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


from sqlalchemy import event  # noqa: E402


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session):
    pending = session.info.pop("pending_events", [])
    if pending:
        from .services import events

        for uid, ev in pending:
            events.publish(uid, ev)


@event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session):
    session.info.pop("pending_events", None)
