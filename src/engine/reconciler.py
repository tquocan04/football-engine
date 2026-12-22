from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from src.domain.models import LiveStanding, Match, MatchEvent, MatchSnapshot
from src.engine.projector import project_match


def _rebuild_team_standing(
    db: Session,
    *,
    competition_id: int,
    season_id: int,
    team_id: int,
    team_name: str,
) -> None:
    """Tính lại 1 dòng live_standings cho đúng team_id từ toàn bộ match_snapshots (LIVE/FINISHED)."""
    # Lấy tất cả (Match, MatchSnapshot) của đội này trong cùng (giải, mùa) đã đá (LIVE hoặc FINISHED)
    rows = db.execute(
        select(Match, MatchSnapshot)
        .join(MatchSnapshot, Match.match_id == MatchSnapshot.match_id)
        .where(
            Match.competition_id == competition_id,
            Match.season_id == season_id,
            MatchSnapshot.status.in_(("LIVE", "FINISHED")),
            or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
        )
    ).all()

    played = won = drawn = lost = goals_for = goals_against = 0

    for match, snap in rows:
        played += 1
        if match.home_team_id == team_id:
            gf, ga = snap.home_score, snap.away_score
        else:
            gf, ga = snap.away_score, snap.home_score

        goals_for += gf
        goals_against += ga

        if gf > ga:
            won += 1
        elif gf < ga:
            lost += 1
        else:
            drawn += 1


    points = won * 3 + drawn

    stmt = (
        pg_insert(LiveStanding)
        .values(
            competition_id=competition_id,
            season_id=season_id,
            team_id=team_id,
            team_name=team_name,
            played=played,
            won=won,
            drawn=drawn,
            lost=lost,
            goals_for=goals_for,
            goals_against=goals_against,
            points=points,
            updated_at=func.now(),
        )
        .on_conflict_do_update(
            index_elements=["competition_id", "season_id", "team_id"],
            set_={
                "team_name": team_name,
                "played": played,
                "won": won,
                "drawn": drawn,
                "lost": lost,
                "goals_for": goals_for,
                "goals_against": goals_against,
                "points": points,
                "updated_at": func.now(),
            },
        )
    )

    db.execute(stmt)


def reconcile_match(db: Session, match_id: int) -> MatchSnapshot:
    """Rebuild match_snapshots và live_standings cho 1 trận đấu trong 1 transaction an toàn."""
    # 1. Khóa dòng trận đấu (Row-level lock) chống 2 worker xử lý trùng 1 match_id
    match = db.scalar(
        select(Match).where(Match.match_id == match_id).with_for_update()
    )
    if match is None:
        raise ValueError(f"Match {match_id} not found")

    # 2. Đọc toàn bộ event của trận theo đúng sequence ASC (dùng index idx_match_events_match_seq)
    events = db.scalars(
        select(MatchEvent)
        .where(MatchEvent.match_id == match_id)
        .order_by(MatchEvent.sequence.asc())
    ).all()

    # 3. Gọi Pure Projection Engine (Bước 3.1)
    proj = project_match(match.home_team_id, match.away_team_id, events)

    # 4. Đồng bộ status lên matches và Upsert match_snapshots
    match.status = proj.status
    snapshot = db.get(MatchSnapshot, match_id)
    if snapshot is None:
        snapshot = MatchSnapshot(
            match_id=match_id,
            home_score=proj.home_score,
            away_score=proj.away_score,
            status=proj.status,
            version=1,
            last_event_id=proj.last_event_id,
        )
        db.add(snapshot)
    else:
        snapshot.home_score = proj.home_score
        snapshot.away_score = proj.away_score
        snapshot.status = proj.status
        snapshot.version += 1
        snapshot.last_event_id = proj.last_event_id
        snapshot.updated_at = func.now()

    # Đẩy snapshot mới xuống transaction hiện tại để bước tính BXH bên dưới nhìn thấy ngay
    db.flush()

    # 5. Khóa các dòng live_standings theo thứ tự team_id tăng dần (chống Deadlock!)
    teams = sorted(
        [(match.home_team_id, match.home_team_name), (match.away_team_id, match.away_team_name)],
        key=lambda t: t[0],
    )
    db.scalars(
        select(LiveStanding)
        .where(
            LiveStanding.competition_id == match.competition_id,
            LiveStanding.season_id == match.season_id,
            LiveStanding.team_id.in_([t[0] for t in teams]),
        )
        .order_by(LiveStanding.team_id.asc())
        .with_for_update()
    ).all()

    for team_id, team_name in teams:
        _rebuild_team_standing(
            db,
            competition_id=match.competition_id,
            season_id=match.season_id,
            team_id=team_id,
            team_name=team_name,
        )

    db.commit()
    db.refresh(snapshot)
    return snapshot