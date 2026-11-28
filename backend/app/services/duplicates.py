"""Duplicate candidate ranking and search service."""

import re
import uuid

from sqlalchemy.orm import Session

from app.models.entities import Issue, User
from app.services.media import phash_similarity
from app.services.spatial import (
    ACTIVE_DUPLICATE_STATUSES,
    coarse_distance_band,
    query_nearby_issues,
    validate_category,
    validate_coordinates,
)

_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "at",
    "by",
    "for",
    "from",
    "in",
    "is",
    "near",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def duplicate_score(
    distance_m: float,
    radius_m: float,
    text_similarity: float,
    image_similarity: float | None = None,
) -> float:
    """Compute weighted duplicate likelihood score in [0, 1] per blueprint specification."""
    if radius_m <= 0 or not 0 <= distance_m <= radius_m:
        return 0.0
    spatial = 1 - distance_m / radius_m
    text = max(0.0, min(1.0, text_similarity))
    if image_similarity is None:
        return 0.65 * spatial + 0.35 * text
    image = max(0.0, min(1.0, image_similarity))
    return 0.5 * spatial + 0.3 * text + 0.2 * image


def _tokenize(text_value: str) -> set[str]:
    tokens = _TOKEN_RE.findall(text_value.lower())
    return {t for t in tokens if t not in _STOPWORDS and len(t) > 1}


def compute_text_similarity(a: str, b: str) -> float:
    """Calculate token Jaccard similarity between two issue descriptions."""
    ta = _tokenize(a)
    tb = _tokenize(b)
    if not ta or not tb:
        return 0.0
    intersection = len(ta & tb)
    union = len(ta | tb)
    return intersection / union if union > 0 else 0.0


def search_duplicate_candidates(
    db: Session,
    user: User,
    lat: float,
    lon: float,
    category: str,
    description: str,
    radius_m: float = 40.0,
    query_phash: str | None = None,
    staff_exact: bool = False,
    exclude_issue_id: uuid.UUID | None = None,
    suggestion_threshold: float = 0.65,
) -> list[dict]:
    """Find nearby duplicate candidates and explain why each candidate was surfaced."""
    safe_cat = validate_category(category)
    validate_coordinates(lat, lon)
    safe_radius = max(1.0, min(200.0, float(radius_m)))

    statuses = (
        ("submitted", "verified", "assigned", "in_progress", "reopened")
        if staff_exact
        else ACTIVE_DUPLICATE_STATUSES
    )

    nearby = query_nearby_issues(
        db=db,
        tenant_id=user.tenant_id,
        lat=lat,
        lon=lon,
        radius_m=safe_radius,
        category=safe_cat,
        statuses=statuses,
        use_exact_location=staff_exact,
        limit=20,
    )

    candidates: list[dict] = []
    for issue, dist_m in nearby:
        if exclude_issue_id and issue.id == exclude_issue_id:
            continue

        text_sim = compute_text_similarity(description, issue.description)

        img_sim: float | None = None
        if query_phash and issue.media_items:
            sims = [
                phash_similarity(query_phash, m.phash)
                for m in issue.media_items
                if m.phash and m.review_state != "rejected"
            ]
            valid_sims = [s for s in sims if s is not None]
            if valid_sims:
                img_sim = max(valid_sims)

        score = round(duplicate_score(dist_m, safe_radius, text_sim, img_sim), 4)
        band = coarse_distance_band(dist_m)
        reasons = [
            f"Same category ({issue.category})",
            f"Distance band: {band}",
            f"Text similarity: {int(round(text_sim * 100))}%",
        ]
        if img_sim is not None:
            reasons.append(f"Image similarity: {int(round(img_sim * 100))}%")

        item = {
            "issue_id": str(issue.id),
            "reference_code": issue.reference_code,
            "category": issue.category,
            "status": issue.status,
            "summary": issue.description[:140],
            "public_lat": issue.public_lat if issue.public_lat is not None else None,
            "public_lon": issue.public_lon if issue.public_lon is not None else None,
            "distance_band": band,
            "distance_m": round(dist_m, 2) if staff_exact else None,
            "score": score,
            "suggested": score >= suggestion_threshold,
            "why_shown": reasons,
        }
        candidates.append(item)

    candidates.sort(key=lambda c: c["score"], reverse=True)
    return candidates
