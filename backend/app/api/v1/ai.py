import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_optional_user
from app.db.session import SessionLocal
from app.models.favorite import UserFavorite
from app.models.meditation import Meditation
from app.models.preference import UserPreference
from app.models.session import MeditationSession
from app.models.user import User
from app.schemas.ai import (
    AIRecommendationRequest,
    AIRecommendationResponse,
    AIRecommendedMeditation,
)

router = APIRouter()

MAX_CANDIDATE_POOL = 120
MAX_CANDIDATES = 40
REQUEST_TIMEOUT_SECONDS = 12
DEFAULT_RECOMMENDATION_LIMIT = 3
MAX_RECOMMENDATION_LIMIT = 5

GOAL_KEYWORDS = {
    "stress": {"stress", "stressed", "anxious", "anxiety", "calm", "relax", "reset"},
    "sleep": {"sleep", "bed", "bedtime", "rest", "restful", "night", "insomnia"},
    "focus": {"focus", "clarity", "concentrate", "concentration", "work", "study"},
    "healing": {"healing", "grief", "emotion", "emotional", "release", "self-love"},
    "spiritual": {"spiritual", "mantra", "chant", "awareness", "compassion"},
    "mindfulness": {"mindful", "mindfulness", "present", "presence", "breath", "breathing"},
}

LEVEL_KEYWORDS = {
    "beginner": {"beginner", "new", "easy", "simple", "gentle"},
    "intermediate": {"intermediate"},
    "advanced": {"advanced", "experienced"},
}


def get_db():
    """Open a database session for this request and close it afterward."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def clean_list(value) -> list[str]:
    """Return a compact list of non-empty strings from JSON columns."""
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def duration_matches_preference(preference: str, seconds: int) -> bool:
    if preference == "short":
        return seconds <= 600
    if preference == "medium":
        return 600 < seconds <= 1200
    if preference == "long":
        return seconds > 1200
    return True


def clamp_limit(value: int | None) -> int:
    """Keep recommendation counts within UI-supported bounds."""
    if value is None:
        return DEFAULT_RECOMMENDATION_LIMIT
    return min(MAX_RECOMMENDATION_LIMIT, max(1, int(value)))


def default_intent(limit: int) -> dict:
    """Return a neutral intent shape used by both AI and fallback parsing."""
    return {
        "count": clamp_limit(limit),
        "duration_min_minutes": 0,
        "duration_max_minutes": 0,
        "goal": "",
        "level": "",
        "exclude_recent": False,
        "notes": "",
    }


def parse_intent_locally(user_query: str, limit: int) -> dict:
    """Extract common recommendation constraints without an LLM."""
    intent = default_intent(limit)
    normalized_query = user_query.lower()

    count_match = re.search(
        r"\b(?:top|best)\s*(\d+)\b|\b(\d+)\s*(?:meditations|practices|recommendations)\b",
        normalized_query,
    )
    if count_match:
        intent["count"] = clamp_limit(int(count_match.group(1) or count_match.group(2)))
    elif re.search(r"\b(one|single)\b", normalized_query):
        intent["count"] = 1
    elif re.search(r"\b(two|couple)\b", normalized_query):
        intent["count"] = 2
    elif re.search(r"\b(few|several|some)\b", normalized_query):
        intent["count"] = min(3, clamp_limit(limit))

    max_duration_match = re.search(
        r"\b(?:under|less than|below|up to|max|maximum|within)\s*(\d{1,3})\s*(?:min|mins|minutes)?\b",
        normalized_query,
    )
    if max_duration_match:
        intent["duration_max_minutes"] = int(max_duration_match.group(1))
    elif re.search(r"\b(short|small|quick|brief|mini|few minutes)\b", normalized_query):
        intent["duration_max_minutes"] = 10

    exact_duration_match = re.search(
        r"\b(?:have|got|around|about|for)?\s*(\d{1,3})\s*(?:min|mins|minutes)\b",
        normalized_query,
    )
    if exact_duration_match and not intent["duration_max_minutes"]:
        intent["duration_max_minutes"] = int(exact_duration_match.group(1))

    if re.search(r"\b(medium|10-20|10 to 20)\b", normalized_query):
        intent["duration_min_minutes"] = 10
        intent["duration_max_minutes"] = 20
    if re.search(r"\b(long|longer|deep|spacious)\b", normalized_query):
        intent["duration_min_minutes"] = max(intent["duration_min_minutes"], 20)

    words = set(re.split(r"[^a-z0-9]+", normalized_query))
    for goal, keywords in GOAL_KEYWORDS.items():
        if words & keywords:
            intent["goal"] = goal
            break

    for level, keywords in LEVEL_KEYWORDS.items():
        if words & keywords:
            intent["level"] = level
            break

    intent["exclude_recent"] = bool(
        re.search(r"\b(new|not recent|not recently|haven't done|have not done|different)\b", normalized_query)
    )
    return intent


def meditation_text(meditation: Meditation) -> str:
    values = [
        meditation.title,
        meditation.category,
        meditation.level,
        meditation.description,
        meditation.teacher_name,
        *clean_list(meditation.tags),
        *clean_list(meditation.benefits),
    ]
    return " ".join(value for value in values if value).lower()


def get_user_context(
    db: Session,
    current_user: User | None,
    device_id: int | None,
) -> dict:
    """Load compact personalization context for ranking."""
    preference = None
    favorite_ids: set[int] = set()
    completed_ids: set[int] = set()
    recent_ids: set[int] = set()
    category_counts: dict[str, int] = {}

    if current_user is not None:
        preference = db.query(UserPreference).filter(
            UserPreference.user_id == current_user.id
        ).first()
        favorite_ids = {
            item.meditation_id
            for item in db.query(UserFavorite.meditation_id)
            .filter(UserFavorite.user_id == current_user.id)
            .all()
        }
        session_query = db.query(MeditationSession, Meditation).join(
            Meditation,
            Meditation.id == MeditationSession.meditation_id,
        ).filter(MeditationSession.user_id == current_user.id)
    elif device_id is not None:
        session_query = db.query(MeditationSession, Meditation).join(
            Meditation,
            Meditation.id == MeditationSession.meditation_id,
        ).filter(
            MeditationSession.user_id.is_(None),
            MeditationSession.device_id == device_id,
        )
    else:
        session_query = None

    if session_query is not None:
        rows = session_query.filter(MeditationSession.seconds_listened > 0).all()
        for meditation_session, meditation in rows:
            category = (meditation.category or "").lower()
            if category:
                category_counts[category] = category_counts.get(category, 0) + 1
            recent_ids.add(meditation.id)
            if meditation_session.completed_at is not None:
                completed_ids.add(meditation.id)

    return {
        "preference": preference,
        "favorite_ids": favorite_ids,
        "completed_ids": completed_ids,
        "recent_ids": recent_ids,
        "category_counts": category_counts,
    }


def deterministic_recommendations(
    meditations: list[Meditation],
    user_query: str,
    context: dict,
    intent: dict,
) -> list[AIRecommendedMeditation]:
    """Rank meditations locally when AI is unavailable or returns invalid data."""
    limit = clamp_limit(intent.get("count"))
    query_terms = {
        term
        for term in re.split(r"[^a-z0-9]+", user_query.lower())
        if len(term) >= 3
    }
    preference = context["preference"]

    ranked = []
    for meditation in meditations:
        text = meditation_text(meditation)
        score = 4 if meditation.is_featured else 0
        reasons: list[str] = []

        matched_terms = [term for term in query_terms if term in text]
        if matched_terms:
            score += min(30, len(matched_terms) * 8)
            reasons.append("Matches what you asked for")

        if preference is not None:
            goals = clean_list(preference.goals)
            for goal in goals:
                if goal.lower() in text:
                    score += 14
                    reasons.append(f"Fits your {goal} goal")
                    break
            if duration_matches_preference(
                preference.preferred_duration,
                meditation.duration_sec,
            ):
                score += 10
                if preference.preferred_duration:
                    reasons.append("Fits your preferred length")
            if (
                preference.experience_level
                and meditation.level.lower()
                in {preference.experience_level.lower(), "all levels"}
            ):
                score += 8
                reasons.append("Matches your experience level")

        if meditation.id in context["favorite_ids"]:
            score += 6
            reasons.append("Saved by you")
        if meditation.category.lower() in context["category_counts"]:
            score += min(8, context["category_counts"][meditation.category.lower()] * 2)
        if meditation.id in context["completed_ids"]:
            score -= 12
        if meditation.id in context["recent_ids"]:
            score -= 5

        if not reasons:
            reasons.append("A good fit from the meditation library")
        ranked.append((score, meditation.id, meditation, " · ".join(reasons[:2])))

    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [
        AIRecommendedMeditation(meditation=meditation, reason=reason)
        for _, _, meditation, reason in ranked[:limit]
    ]


def normalize_ai_intent(raw_intent: dict, fallback_intent: dict) -> dict:
    """Validate and clamp intent fields returned by AI."""
    intent = default_intent(fallback_intent.get("count", DEFAULT_RECOMMENDATION_LIMIT))
    intent["count"] = clamp_limit(raw_intent.get("count") or fallback_intent.get("count"))
    for key in ("duration_min_minutes", "duration_max_minutes"):
        value = raw_intent.get(key)
        if isinstance(value, int | float) and value > 0:
            intent[key] = min(180, int(value))
        else:
            intent[key] = int(fallback_intent.get(key) or 0)
    if intent["duration_max_minutes"] and intent["duration_min_minutes"] > intent["duration_max_minutes"]:
        intent["duration_min_minutes"] = 0

    goal = str(raw_intent.get("goal") or fallback_intent.get("goal") or "").lower()
    if goal in GOAL_KEYWORDS:
        intent["goal"] = goal

    level = str(raw_intent.get("level") or fallback_intent.get("level") or "").lower()
    if level in LEVEL_KEYWORDS:
        intent["level"] = level

    intent["exclude_recent"] = bool(
        raw_intent.get("exclude_recent") or fallback_intent.get("exclude_recent")
    )
    intent["notes"] = str(raw_intent.get("notes") or "")[:160]
    return intent


def intent_matches_meditation(meditation: Meditation, intent: dict) -> bool:
    """Check non-duration soft filters such as goal and level."""
    text = meditation_text(meditation)
    goal = intent.get("goal")
    if goal and not any(keyword in text for keyword in GOAL_KEYWORDS.get(goal, set())):
        return False

    level = intent.get("level")
    if level and meditation.level.lower() not in {level, "all levels"}:
        return False
    return True


def filter_candidates(
    meditations: list[Meditation],
    intent: dict,
    context: dict,
) -> list[Meditation]:
    """Apply concrete constraints before ranking."""
    filtered = meditations
    min_minutes = int(intent.get("duration_min_minutes") or 0)
    max_minutes = int(intent.get("duration_max_minutes") or 0)

    if min_minutes:
        filtered = [
            item for item in filtered if item.duration_sec >= min_minutes * 60
        ]
    if max_minutes:
        filtered = [
            item for item in filtered if item.duration_sec <= max_minutes * 60
        ]
    if intent.get("exclude_recent"):
        filtered = [
            item for item in filtered if item.id not in context["recent_ids"]
        ]

    soft_filtered = [
        item for item in filtered if intent_matches_meditation(item, intent)
    ]
    if soft_filtered:
        return soft_filtered
    if filtered:
        return filtered
    return meditations


def serialize_candidate(meditation: Meditation) -> dict:
    return {
        "id": meditation.id,
        "title": meditation.title,
        "category": meditation.category,
        "duration_minutes": round(meditation.duration_sec / 60),
        "level": meditation.level,
        "description": meditation.description[:500],
        "teacher": meditation.teacher_name,
        "tags": clean_list(meditation.tags)[:10],
        "benefits": clean_list(meditation.benefits)[:8],
    }


def build_ai_prompt(
    payload: AIRecommendationRequest,
    candidates: list[Meditation],
    context: dict,
    intent: dict,
) -> str:
    preference = context["preference"]
    preferences = {}
    if preference is not None:
        preferences = {
            "goals": clean_list(preference.goals),
            "preferred_duration": preference.preferred_duration,
            "experience_level": preference.experience_level,
            "preferred_practice_time": preference.preferred_practice_time,
        }

    return json.dumps(
        {
            "task": "Recommend meditations from the provided candidate list.",
            "rules": [
                "Choose only candidate IDs.",
                "Do not invent meditations.",
                "Treat parsed_intent duration and level as hard constraints because the candidate list has already been filtered.",
                "Do not diagnose the user.",
                "Do not make medical or therapeutic claims.",
                "Keep each reason warm, practical, and under 120 characters.",
            ],
            "user_request": payload.query,
            "limit": clamp_limit(intent.get("count")),
            "parsed_intent": intent,
            "user_preferences": preferences,
            "favorite_ids": sorted(context["favorite_ids"]),
            "completed_ids": sorted(context["completed_ids"]),
            "recently_played_ids": sorted(context["recent_ids"]),
            "candidates": [serialize_candidate(item) for item in candidates],
        },
        ensure_ascii=True,
    )


def build_intent_prompt(payload: AIRecommendationRequest) -> str:
    return json.dumps(
        {
            "task": "Extract structured recommendation intent. Do not recommend content.",
            "rules": [
                "Map short, small, quick, brief, or few minutes to duration_max_minutes=10 unless an exact duration is given.",
                "Map one/single to count=1, couple/two to count=2, few/several/some to count=3.",
                "For 'under N minutes' or 'less than N minutes', set duration_max_minutes=N.",
                "Use empty strings when goal or level is not clear.",
                "Goals must be one of stress, sleep, focus, healing, spiritual, mindfulness, or empty.",
                "Levels must be one of beginner, intermediate, advanced, or empty.",
            ],
            "default_count": payload.limit,
            "user_request": payload.query,
        },
        ensure_ascii=True,
    )


def request_openai_json(schema_name: str, schema: dict, system_content: str, user_content: str) -> dict:
    """Call OpenAI Responses API and parse structured JSON output."""
    request_body = {
        "model": settings.OPENAI_MODEL,
        "store": False,
        "input": [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": schema_name,
                "strict": True,
                "schema": schema,
            }
        },
    }

    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(request_body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        response_payload = json.loads(response.read().decode("utf-8"))
    return json.loads(extract_output_text(response_payload))


def call_openai_intent(payload: AIRecommendationRequest, fallback_intent: dict) -> dict:
    """Use AI to parse natural language into backend-enforced constraints."""
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "count": {"type": "integer", "minimum": 1, "maximum": MAX_RECOMMENDATION_LIMIT},
            "duration_min_minutes": {"type": "integer", "minimum": 0, "maximum": 180},
            "duration_max_minutes": {"type": "integer", "minimum": 0, "maximum": 180},
            "goal": {
                "type": "string",
                "enum": ["", "stress", "sleep", "focus", "healing", "spiritual", "mindfulness"],
            },
            "level": {
                "type": "string",
                "enum": ["", "beginner", "intermediate", "advanced"],
            },
            "exclude_recent": {"type": "boolean"},
            "notes": {"type": "string", "maxLength": 160},
        },
        "required": [
            "count",
            "duration_min_minutes",
            "duration_max_minutes",
            "goal",
            "level",
            "exclude_recent",
            "notes",
        ],
    }
    raw_intent = request_openai_json(
        "meditation_recommendation_intent",
        schema,
        "You extract structured search intent for a meditation recommendation system.",
        build_intent_prompt(payload),
    )
    return normalize_ai_intent(raw_intent, fallback_intent)


def extract_output_text(response_payload: dict) -> str:
    if isinstance(response_payload.get("output_text"), str):
        return response_payload["output_text"]

    text_parts = []
    for output in response_payload.get("output", []):
        for content in output.get("content", []):
            text = content.get("text")
            if isinstance(text, str):
                text_parts.append(text)
    return "\n".join(text_parts)


def call_openai_recommendations(
    payload: AIRecommendationRequest,
    candidates: list[Meditation],
    context: dict,
    intent: dict,
) -> list[dict]:
    """Ask OpenAI to rank candidates and return raw recommendation objects."""
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "recommendations": {
                "type": "array",
                "minItems": 1,
                "maxItems": clamp_limit(intent.get("count")),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "meditation_id": {"type": "integer"},
                        "reason": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 160,
                        },
                    },
                    "required": ["meditation_id", "reason"],
                },
            },
        },
        "required": ["recommendations"],
    }
    parsed = request_openai_json(
        "meditation_recommendations",
        schema,
        (
            "You are a careful meditation recommendation ranker. "
            "Return JSON only and never provide medical advice."
        ),
        build_ai_prompt(payload, candidates, context, intent),
    )
    return parsed.get("recommendations", [])


def validated_ai_items(
    raw_items: list[dict],
    candidates_by_id: dict[int, Meditation],
    limit: int,
) -> list[AIRecommendedMeditation]:
    items: list[AIRecommendedMeditation] = []
    seen_ids: set[int] = set()
    for raw_item in raw_items:
        meditation_id = raw_item.get("meditation_id")
        if meditation_id in seen_ids or meditation_id not in candidates_by_id:
            continue
        reason = str(raw_item.get("reason", "")).strip()
        if not reason:
            reason = "Selected from the meditation library for this moment"
        items.append(
            AIRecommendedMeditation(
                meditation=candidates_by_id[meditation_id],
                reason=reason[:160],
            )
        )
        seen_ids.add(meditation_id)
        if len(items) >= limit:
            break
    return items


@router.post("/recommendations", response_model=AIRecommendationResponse)
def recommend_meditations(
    payload: AIRecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    """Recommend published meditations from user intent and saved context."""
    meditations = db.query(Meditation).filter(
        Meditation.is_published.is_(True)
    ).order_by(
        Meditation.is_featured.desc(),
        Meditation.created_at.desc(),
        Meditation.id.desc(),
    ).limit(MAX_CANDIDATE_POOL).all()
    if not meditations:
        return AIRecommendationResponse(
            items=[],
            fallback=True,
            message="No published meditations are available yet.",
        )

    context = get_user_context(db, current_user, payload.device_id)
    fallback_intent = parse_intent_locally(payload.query, payload.limit)
    intent = fallback_intent
    intent_source = "standard recommendations"
    if settings.OPENAI_API_KEY:
        try:
            intent = call_openai_intent(payload, fallback_intent)
            intent_source = "AI intent and ranking"
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError):
            intent = fallback_intent
            intent_source = "standard recommendations"

    filtered_meditations = filter_candidates(meditations, intent, context)[:MAX_CANDIDATES]
    fallback_items = deterministic_recommendations(
        filtered_meditations,
        payload.query,
        context,
        intent,
    )

    if not settings.OPENAI_API_KEY:
        return AIRecommendationResponse(
            items=fallback_items,
            fallback=True,
            message="AI recommendations are not configured yet; using standard recommendations.",
        )

    try:
        raw_items = call_openai_recommendations(
            payload,
            filtered_meditations,
            context,
            intent,
        )
        ai_items = validated_ai_items(
            raw_items,
            {item.id: item for item in filtered_meditations},
            clamp_limit(intent.get("count")),
        )
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return AIRecommendationResponse(
            items=fallback_items,
            fallback=True,
            message="Using standard recommendations while AI is unavailable.",
        )

    if not ai_items:
        return AIRecommendationResponse(
            items=fallback_items,
            fallback=True,
            message="Using standard recommendations while AI is unavailable.",
        )

    return AIRecommendationResponse(items=ai_items, message=intent_source)
