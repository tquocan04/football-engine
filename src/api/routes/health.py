from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.core.database import get_db

router = APIRouter(tags=["health"])

@router.get("/health")
def health_check() -> dict[str, str]:
    try:
        return {"status": "ok"}
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal Server Error",
        )

@router.get("/health-db")
# db: Session = Depends(get_db) -> Dependency Injection cua FastAPI
def health_db_check(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("select 1"))
        return {"database": "connected"}
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        )