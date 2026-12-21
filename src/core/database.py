from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from src.core.config import settings

# Tạo engine quản lý connection pool tới Postgres
engine = create_engine(
    settings.database_url,
    echo=settings.debug,        # SQLAlchemy sẽ in toàn bộ câu lệnh SQL thật nó gửi xuống Postgres ra terminal
    pool_pre_ping=True,         # trước khi giao một kết nối cũ trong bể cho code dùng, SQLAlchemy sẽ "ping" nhẹ kiểm tra kết nối còn sống không. Nếu container postgres_db bị restart giữa chừng, nó tự nối lại chứ không văng lỗi.
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
)

class Base(DeclarativeBase):
    pass

def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()