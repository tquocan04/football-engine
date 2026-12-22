from fastapi import APIRouter, Depends, HTTPException, Response, status

from sqlalchemy.orm import Session

from src.core.database import get_db
from src.domain.schemas import MatchSnapshotResponse
from src.domain.models import MatchSnapshot

router = APIRouter(prefix="/matches", tags=["matches"])

@router.get("/{match_id}/snapshot", response_model=MatchSnapshotResponse)
def get_snapshot_by_match_id(
    match_id: int,
    response: Response,
    db: Session = Depends(get_db),
) -> MatchSnapshotResponse:
    snap = db.get(MatchSnapshot, match_id)
    if snap is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Match snapshot not found",
        )

    response.status_code = status.HTTP_200_OK
    return snap

