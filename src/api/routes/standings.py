from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.database import get_db
from src.domain.schemas import StandingRowResponse
from src.domain.models import LiveStanding

router = APIRouter(prefix="/standings", tags=["standings"])

@router.get("", response_model=list[StandingRowResponse])
def get_standings(
    competition_id: int, 
    season_id: int,
    response: Response,
    db: Session = Depends(get_db),
) -> list[LiveStanding]:
    
    result = db.scalars(
        select(LiveStanding)
        .where(LiveStanding.competition_id==competition_id, LiveStanding.season_id==season_id)
        .order_by(
            LiveStanding.points.desc(),
            LiveStanding.goals_difference.desc(),
            LiveStanding.goals_for.desc(),
            LiveStanding.team_name.asc(),
        )
    ).all()


    return list(result)

