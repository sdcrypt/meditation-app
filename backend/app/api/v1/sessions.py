from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from app.api.v1.program_utils import sync_user_programs_for_meditation
from app.core.dependencies import get_current_user, get_optional_user
from app.db.session import SessionLocal
from app.models.meditation import Meditation
from app.models.program import Program, ProgramMeditation, UserProgram
from app.models.session import MeditationSession, MeditationSessionActivity
from app.models.user import User
from app.schemas.session import (
    BreathingProgress,
    DailyActivity,
    DeviceSyncRequest,
    DeviceSyncResponse,
    ProgressSummary,
    SessionComplete,
    SessionHistoryItem,
    SessionHistoryResponse,
    SessionProgress,
    SessionRead,
    SessionStart,
)

router = APIRouter()
MINIMUM_STREAK_SECONDS = 60
TIMEZONE_ALIASES = {
    # Browsers and older operating systems may still return these valid legacy
    # IANA identifiers even when the container only ships their canonical name.
    "Asia/Calcutta": "Asia/Kolkata",
    "Asia/Katmandu": "Asia/Kathmandu",
    "US/Eastern": "America/New_York",
    "US/Central": "America/Chicago",
    "US/Mountain": "America/Denver",
    "US/Pacific": "America/Los_Angeles",
}


def get_db():
    """Open a database session for this request and close it afterward."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_owned_session(
    db: Session,
    session_id: int,
    device_id: int,
    current_user: User | None,
) -> MeditationSession:
    """Find a listening session that belongs to the user or device."""
    query = db.query(MeditationSession).filter(
        MeditationSession.id == session_id, MeditationSession.breathing_key.is_(None)
    )
    if current_user is not None:
        query = query.filter(
            or_(
                MeditationSession.user_id == current_user.id,
                (
                    (MeditationSession.user_id.is_(None))
                    & (MeditationSession.device_id == device_id)
                ),
            )
        )
    else:
        query = query.filter(
            MeditationSession.user_id.is_(None),
            MeditationSession.device_id == device_id,
        )

    meditation_session = query.first()
    if meditation_session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if current_user is not None and meditation_session.user_id is None:
        meditation_session.user_id = current_user.id
    return meditation_session


def owned_sessions_query(
    db: Session,
    device_id: int,
    current_user: User | None,
):
    """Build a session query for the signed-in user or anonymous device."""
    query = db.query(MeditationSession)
    if current_user is not None:
        return query.filter(MeditationSession.user_id == current_user.id)
    return query.filter(
        MeditationSession.user_id.is_(None),
        MeditationSession.device_id == device_id,
    )


def get_meditation_duration(db: Session, meditation_id: int) -> int:
    """Return the saved duration for a meditation."""
    duration = db.query(Meditation.duration_sec).filter(
        Meditation.id == meditation_id
    ).scalar()
    if duration is None:
        raise HTTPException(status_code=404, detail="Meditation not found")
    return duration


def validate_program_context(
    db: Session,
    payload: SessionStart,
    current_user: User | None,
) -> int | None:
    """Check that a program play belongs to an enrolled user and program."""
    if payload.program_id is None:
        return None
    if current_user is None:
        raise HTTPException(status_code=401, detail="Login required to play from a program")

    program = db.query(Program.id).filter(
        Program.id == payload.program_id,
        Program.is_published.is_(True),
    ).first()
    if program is None:
        raise HTTPException(status_code=404, detail="Program not found")

    enrollment = db.query(UserProgram.id).filter(
        UserProgram.user_id == current_user.id,
        UserProgram.program_id == payload.program_id,
    ).first()
    if enrollment is None:
        raise HTTPException(status_code=403, detail="Start this program before playing it")

    program_meditation = db.query(ProgramMeditation.id).filter(
        ProgramMeditation.program_id == payload.program_id,
        ProgramMeditation.meditation_id == payload.meditation_id,
    ).first()
    if program_meditation is None:
        raise HTTPException(status_code=400, detail="Meditation is not part of this program")
    return payload.program_id


def apply_progress(
    db: Session,
    meditation_session: MeditationSession,
    payload: SessionProgress,
    duration_sec: int,
) -> None:
    """Save the latest listening position and mindful time for a session."""
    previous_seconds = meditation_session.seconds_listened
    meditation_session.last_position_sec = min(payload.position_sec, duration_sec)
    # Heartbeats can arrive out of order. Never move accumulated listening time
    # backwards, and never credit more than the meditation's full duration.
    meditation_session.seconds_listened = min(
        max(meditation_session.seconds_listened, payload.seconds_listened),
        duration_sec,
    )
    listened_delta = meditation_session.seconds_listened - previous_seconds
    if listened_delta > 0:
        meditation_session.last_listened_at = func.now()
        db.add(
            MeditationSessionActivity(
                session_id=meditation_session.id,
                seconds_listened=listened_delta,
            )
        )


def parse_timezone(timezone_name: str) -> ZoneInfo:
    """Turn a browser timezone name into a timezone the server can use."""
    canonical_name = TIMEZONE_ALIASES.get(timezone_name, timezone_name)
    try:
        return ZoneInfo(canonical_name)
    except ZoneInfoNotFoundError as error:
        raise HTTPException(status_code=400, detail="Invalid timezone") from error


def as_local_date(value: datetime, timezone: ZoneInfo) -> date:
    """Convert a saved time into the listener's local calendar date."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(timezone).date()


def calculate_streaks(qualifying_dates: set[date], today: date) -> tuple[int, int]:
    """Calculate the current and longest streak from active practice dates."""
    if not qualifying_dates:
        return 0, 0

    if today in qualifying_dates:
        cursor = today
    elif today - timedelta(days=1) in qualifying_dates:
        cursor = today - timedelta(days=1)
    else:
        cursor = None

    current_streak = 0
    while cursor is not None and cursor in qualifying_dates:
        current_streak += 1
        cursor -= timedelta(days=1)

    longest_streak = 0
    running_streak = 0
    previous_date: date | None = None
    for activity_date in sorted(qualifying_dates):
        if previous_date is not None and activity_date == previous_date + timedelta(days=1):
            running_streak += 1
        else:
            running_streak = 1
        longest_streak = max(longest_streak, running_streak)
        previous_date = activity_date

    return current_streak, longest_streak


# Seconds per cycle with and without holds. Snapshot the duration for history.
BREATH_LENGTHS = {
    "Equal breathing": (8, 8),
    "Box breathing": (16, 8),
    "4-7-8 breathing": (19, 12),
    "Extended exhale": (10, 10),
    "Coherent breathing": (10, 10),
}


@router.put("/breathing")
def save_breathing(
    payload: BreathingProgress,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Persist cumulative active seconds. One attempt can be safely retried."""
    key = str(payload.attempt)
    owner = current_user.id if current_user else None
    cycle = BREATH_LENGTHS[payload.technique][int(payload.skip_holds)]
    if (payload.duration_sec is None) == (payload.cycles is None):
        raise HTTPException(status_code=422, detail="Choose duration or cycles")
    if payload.duration_sec and payload.skip_holds and payload.technique != "4-7-8 breathing":
        raise HTTPException(status_code=422, detail="This pattern has fixed phases")
    duration = payload.duration_sec or cycle * payload.cycles
    if payload.elapsed_sec > duration:
        raise HTTPException(status_code=422, detail="Practice exceeds planned duration")
    details = dict(technique=payload.technique, cycles=payload.cycles,
                   skip_holds=payload.skip_holds, cycle_sec=cycle)
    if payload.duration_sec:
        details["duration_sec"] = duration
    db.execute(insert(MeditationSession).values(
        breathing_key=key, breathing=details, device_id=payload.device_id, user_id=owner,
    ).on_conflict_do_nothing(index_elements=["breathing_key"]))
    # Serialize overlapping heartbeats before calculating the activity delta.
    row = db.query(MeditationSession).filter(
        MeditationSession.breathing_key == key,
        MeditationSession.device_id == payload.device_id,
    ).with_for_update().one_or_none()
    if row is None or row.user_id not in (None, owner):
        raise HTTPException(status_code=404, detail="Practice not found")
    if row.breathing != details:
        raise HTTPException(status_code=409, detail="Practice settings changed")
    row.user_id = owner
    if payload.elapsed_sec > row.seconds_listened:
        apply_progress(db, row, SessionProgress(
            device_id=payload.device_id, position_sec=payload.elapsed_sec,
            seconds_listened=payload.elapsed_sec,
        ), duration)
        if payload.elapsed_sec == duration:
            row.completed_at = func.now()
    result = {"id": row.id, "elapsed_sec": row.seconds_listened}
    db.commit()
    return result


@router.post("/start", response_model=SessionRead)
def start_session(
    payload: SessionStart,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Start a listening session or reuse an unfinished one."""
    meditation = db.query(Meditation).filter(
        Meditation.id == payload.meditation_id,
        Meditation.is_published.is_(True),
    ).first()
    if meditation is None:
        raise HTTPException(status_code=404, detail="Meditation not found")
    if not meditation.audio_url:
        raise HTTPException(status_code=409, detail="Meditation audio is unavailable")
    program_id = validate_program_context(db, payload, current_user)

    existing_query = db.query(MeditationSession).filter(
        MeditationSession.meditation_id == payload.meditation_id,
        MeditationSession.completed_at.is_(None),
    )
    if program_id is None:
        existing_query = existing_query.filter(MeditationSession.program_id.is_(None))
    else:
        existing_query = existing_query.filter(MeditationSession.program_id == program_id)
    if current_user is not None:
        existing_query = existing_query.filter(
            or_(
                MeditationSession.user_id == current_user.id,
                (
                    (MeditationSession.user_id.is_(None))
                    & (MeditationSession.device_id == payload.device_id)
                ),
            )
        )
    else:
        existing_query = existing_query.filter(
            MeditationSession.user_id.is_(None),
            MeditationSession.device_id == payload.device_id,
        )

    existing_session = existing_query.order_by(
        MeditationSession.started_at.desc()
    ).first()
    if existing_session is not None:
        if current_user is not None and existing_session.user_id is None:
            existing_session.user_id = current_user.id
            db.commit()
            db.refresh(existing_session)
        return existing_session

    meditation_session = MeditationSession(
        meditation_id=payload.meditation_id,
        program_id=program_id,
        device_id=payload.device_id,
        user_id=current_user.id if current_user is not None else None,
    )
    db.add(meditation_session)
    db.commit()
    db.refresh(meditation_session)
    return meditation_session


@router.patch("/{session_id}/progress", response_model=SessionRead)
def update_progress(
    session_id: int,
    payload: SessionProgress,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Save the latest progress for an active listening session."""
    meditation_session = get_owned_session(
        db,
        session_id,
        payload.device_id,
        current_user,
    )
    if meditation_session.completed_at is not None:
        return meditation_session

    duration_sec = get_meditation_duration(db, meditation_session.meditation_id)
    apply_progress(db, meditation_session, payload, duration_sec)
    db.commit()
    db.refresh(meditation_session)
    return meditation_session


@router.post("/{session_id}/complete", response_model=SessionRead)
def complete_session(
    session_id: int,
    payload: SessionComplete,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Mark a listening session as completed."""
    meditation_session = get_owned_session(
        db,
        session_id,
        payload.device_id,
        current_user,
    )
    if meditation_session.completed_at is not None:
        return meditation_session

    duration_sec = get_meditation_duration(db, meditation_session.meditation_id)
    apply_progress(db, meditation_session, payload, duration_sec)
    meditation_session.last_position_sec = duration_sec
    meditation_session.completed_at = func.now()
    if current_user is not None:
        db.flush()
        sync_user_programs_for_meditation(
            db,
            current_user,
            meditation_session.meditation_id,
            meditation_session.program_id,
        )
    db.commit()
    db.refresh(meditation_session)
    return meditation_session


@router.get("/progress/{device_id}", response_model=ProgressSummary)
def progress_summary(
    device_id: int,
    timezone_name: str = Query(default="UTC", alias="timezone", max_length=100),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Return mindful minutes, streaks, and recent activity."""
    timezone = parse_timezone(timezone_name)
    sessions = owned_sessions_query(db, device_id, current_user).filter(
        MeditationSession.seconds_listened > 0,
    ).all()

    total_seconds = sum(item.seconds_listened for item in sessions)
    completed_sessions = sum(item.completed_at is not None for item in sessions)
    session_ids = [item.id for item in sessions]
    activity_by_date: dict[date, int] = defaultdict(int)
    activity_seconds_by_session: dict[int, int] = defaultdict(int)

    if session_ids:
        activities = db.query(MeditationSessionActivity).filter(
            MeditationSessionActivity.session_id.in_(session_ids)
        ).all()
        for activity in activities:
            activity_date = as_local_date(activity.recorded_at, timezone)
            activity_by_date[activity_date] += activity.seconds_listened
            activity_seconds_by_session[activity.session_id] += activity.seconds_listened

    # Sessions that began before event tracking may have only part of their
    # mindful time represented by activity rows. Reconcile the residual once.
    for meditation_session in sessions:
        residual_seconds = max(
            0,
            meditation_session.seconds_listened
            - activity_seconds_by_session[meditation_session.id],
        )
        if residual_seconds == 0:
            continue
        fallback_timestamp = (
            meditation_session.completed_at
            or meditation_session.last_listened_at
            or meditation_session.started_at
        )
        activity_by_date[as_local_date(fallback_timestamp, timezone)] += residual_seconds

    completed_dates = {
        as_local_date(item.completed_at, timezone)
        for item in sessions
        if item.completed_at is not None
    }
    qualifying_dates = completed_dates | {
        activity_date
        for activity_date, seconds in activity_by_date.items()
        if seconds >= MINIMUM_STREAK_SECONDS
    }

    today = datetime.now(timezone).date()
    current_streak, longest_streak = calculate_streaks(qualifying_dates, today)
    last_7_days = []
    for days_ago in range(6, -1, -1):
        activity_date = today - timedelta(days=days_ago)
        seconds = activity_by_date.get(activity_date, 0)
        last_7_days.append(
            DailyActivity(
                date=activity_date,
                day_label=activity_date.strftime("%a")[0],
                mindful_seconds=seconds,
                mindful_minutes=round(seconds / 60),
                qualifies_for_streak=activity_date in qualifying_dates,
            )
        )

    today_seconds = activity_by_date.get(today, 0)
    return ProgressSummary(
        mindful_seconds=total_seconds,
        mindful_minutes=round(total_seconds / 60),
        total_sessions=len(sessions),
        completed_sessions=completed_sessions,
        current_streak=current_streak,
        longest_streak=longest_streak,
        today_seconds=today_seconds,
        today_minutes=round(today_seconds / 60),
        last_7_days=last_7_days,
    )


@router.get("/history/{device_id}", response_model=SessionHistoryResponse)
def session_history(
    device_id: int,
    limit: int = Query(default=10, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Return both practice types in a single chronological feed."""
    base_query = db.query(MeditationSession, Meditation).outerjoin(
        Meditation,
        Meditation.id == MeditationSession.meditation_id,
    )
    if current_user is not None:
        base_query = base_query.filter(MeditationSession.user_id == current_user.id)
    else:
        base_query = base_query.filter(
            MeditationSession.user_id.is_(None),
            MeditationSession.device_id == device_id,
        )
    base_query = base_query.filter(
        MeditationSession.seconds_listened > 0,
        or_(Meditation.id.isnot(None), MeditationSession.breathing_key.isnot(None)),
    )
    total = base_query.count()
    rows = base_query.order_by(
        func.coalesce(
            MeditationSession.last_listened_at,
            MeditationSession.completed_at,
            MeditationSession.started_at,
        ).desc(),
        MeditationSession.id.desc(),
    ).offset(offset).limit(limit).all()

    items = []
    for meditation_session, meditation in rows:
        last_activity_at = (
            meditation_session.last_listened_at
            or meditation_session.completed_at
            or meditation_session.started_at
        )
        breath = meditation_session.breathing
        if breath:
            duration = breath.get("duration_sec") or breath["cycles"] * breath["cycle_sec"]
        else:
            duration = meditation.duration_sec
        progress_percent = min(
            100,
            round(
                meditation_session.last_position_sec
                / max(duration, 1)
                * 100
            ),
        )
        items.append(
            SessionHistoryItem(
                id=meditation_session.id,
                meditation_id=meditation_session.meditation_id,
                practice_type="breathing" if breath else "meditation",
                cycles=breath.get("cycles") if breath else None,
                completed_cycles=meditation_session.seconds_listened // breath["cycle_sec"] if breath else None,
                skip_holds=breath["skip_holds"] if breath else None,
                title=breath["technique"] if breath else meditation.title,
                category="Breathing" if breath else meditation.category,
                teacher_name="" if breath else meditation.teacher_name,
                artwork_url=None if breath else meditation.artwork_url,
                meditation_duration_sec=duration,
                seconds_listened=meditation_session.seconds_listened,
                last_position_sec=meditation_session.last_position_sec,
                progress_percent=progress_percent,
                started_at=meditation_session.started_at,
                last_activity_at=last_activity_at,
                completed_at=meditation_session.completed_at,
                is_completed=meditation_session.completed_at is not None,
            )
        )

    return SessionHistoryResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/sync-device", response_model=DeviceSyncResponse)
def sync_device_sessions(
    payload: DeviceSyncRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link anonymous listening sessions from this browser to the user."""
    updated = db.query(MeditationSession).filter(
        MeditationSession.device_id == payload.device_id,
        MeditationSession.user_id.is_(None),
    ).update(
        {MeditationSession.user_id: current_user.id},
        synchronize_session=False,
    )
    db.commit()
    return DeviceSyncResponse(
        device_id=payload.device_id,
        user_id=current_user.id,
        attached_sessions=updated,
    )


@router.get("/stats/{device_id}")
def stats(
    device_id: int,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Backward-compatible lightweight stats endpoint."""
    total_seconds = owned_sessions_query(db, device_id, current_user).with_entities(
        func.sum(MeditationSession.seconds_listened)
    ).scalar() or 0
    return {"total_minutes": round(total_seconds / 60)}
