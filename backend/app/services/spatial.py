"""Geospatial queries, pin coarsening, ward polygon routing, and PostGIS SQL builder."""

import math
import uuid

from shapely.geometry import Point, shape
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.entities import Issue, Ward

ALLOWED_CATEGORIES = (
    "pothole",
    "garbage",
    "streetlight",
    "waterlogging",
    "footpath",
    "other",
)
PUBLIC_VISIBLE_STATUSES = ("verified", "assigned", "in_progress", "resolved", "closed")
ACTIVE_DUPLICATE_STATUSES = ("verified", "assigned", "in_progress", "reopened")

_EARTH_RADIUS_M = 6_371_000.0
_BOUNDARY_AMBIGUITY_DEG = 0.00015  # ~16 metres at Kolkata latitude


def validate_category(category: str) -> str:
    """Ensure issue category matches allowed allowlist."""
    normalized = category.strip().lower()
    if normalized not in ALLOWED_CATEGORIES:
        raise AppError(
            422,
            "INVALID_CATEGORY",
            f"Category must be one of: {', '.join(ALLOWED_CATEGORIES)}.",
        )
    return normalized


def validate_coordinates(lat: float, lon: float) -> tuple[float, float]:
    """Validate WGS84 coordinates."""
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        raise AppError(422, "INVALID_COORDINATES", "Latitude/longitude out of bounds.")
    if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
        raise AppError(422, "INVALID_COORDINATES", "Invalid coordinate number.")
    return float(lat), float(lon)


def coarsen_public_point(lat: float, lon: float) -> tuple[float, float]:
    """Snap coordinates onto an approximate ~30m grid so exact private pins aren't published."""
    step = 0.0003
    return round(round(lat / step) * step, 6), round(round(lon / step) * step, 6)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute geodesic distance in metres between two WGS84 points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(dlambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return _EARTH_RADIUS_M * c


def coarse_distance_band(distance_m: float) -> str:
    """Bucket exact distance into a privacy-safe coarse distance band for citizens."""
    if distance_m < 10.0:
        return "< 10m"
    if distance_m < 25.0:
        return "10-25m"
    if distance_m <= 40.0:
        return "25-40m"
    if distance_m <= 100.0:
        return "40-100m"
    return "> 100m"


def build_postgis_nearby_sql(use_exact_location: bool = False) -> str:
    """Return parameterized PostGIS geography radius query (SRID 4326, distance in metres)."""
    col = "location" if use_exact_location else "public_location"
    visibility_filter = "" if use_exact_location else "AND visibility = 'public'\n"
    return f"""
SELECT id,
       ST_Distance({col}, q.pt) AS distance_m
FROM issues
CROSS JOIN (
    SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography AS pt
) q
WHERE tenant_id = :tenant_id
  {visibility_filter}  AND status = ANY(:statuses)
  AND {col} IS NOT NULL
  AND ST_DWithin({col}, q.pt, :radius_m)
ORDER BY distance_m ASC
LIMIT :limit
""".strip()


def query_nearby_issues(
    db: Session,
    tenant_id: uuid.UUID,
    lat: float,
    lon: float,
    radius_m: float = 40.0,
    category: str | None = None,
    statuses: tuple[str, ...] = ACTIVE_DUPLICATE_STATUSES,
    use_exact_location: bool = False,
    limit: int = 20,
) -> list[tuple[Issue, float]]:
    """Query nearby issues within radius_m (clamped to [1, 200] metres)."""
    validate_coordinates(lat, lon)
    safe_radius = max(1.0, min(200.0, float(radius_m)))
    safe_limit = max(1, min(20, int(limit)))

    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"

    if dialect == "postgresql":
        sql = build_postgis_nearby_sql(use_exact_location=use_exact_location)
        rows = db.execute(
            text(sql),
            {
                "lon": lon,
                "lat": lat,
                "tenant_id": str(tenant_id),
                "statuses": list(statuses),
                "radius_m": safe_radius,
                "limit": safe_limit,
            },
        ).fetchall()
        id_dist = {row[0]: float(row[1]) for row in rows}
        if not id_dist:
            return []
        issues = db.scalars(
            select(Issue).where(Issue.id.in_(list(id_dist.keys())))
        ).all()
        filtered = [
            (issue, id_dist[issue.id])
            for issue in issues
            if (category is None or issue.category == category)
        ]
        filtered.sort(key=lambda pair: pair[1])
        return filtered[:safe_limit]

    # SQLite fallback using bounding-box prefilter + exact Haversine distance
    lat_delta = (safe_radius / _EARTH_RADIUS_M) * (180.0 / math.pi) * 1.25
    lon_delta = lat_delta / max(0.2, math.cos(math.radians(lat)))

    stmt = select(Issue).where(
        Issue.tenant_id == tenant_id,
        Issue.status.in_(statuses),
    )
    if category is not None:
        stmt = stmt.where(Issue.category == category)

    if use_exact_location:
        stmt = stmt.where(
            Issue.lat.between(lat - lat_delta, lat + lat_delta),
            Issue.lon.between(lon - lon_delta, lon + lon_delta),
        )
    else:
        stmt = stmt.where(
            Issue.visibility == "public",
            Issue.public_lat.is_not(None),
            Issue.public_lon.is_not(None),
            Issue.public_lat.between(lat - lat_delta, lat + lat_delta),
            Issue.public_lon.between(lon - lon_delta, lon + lon_delta),
        )

    candidates = db.scalars(stmt).all()
    results: list[tuple[Issue, float]] = []
    for issue in candidates:
        c_lat = issue.lat if use_exact_location else issue.public_lat
        c_lon = issue.lon if use_exact_location else issue.public_lon
        if c_lat is None or c_lon is None:
            continue
        dist = haversine_m(lat, lon, c_lat, c_lon)
        if dist <= safe_radius:
            results.append((issue, dist))
    results.sort(key=lambda pair: pair[1])
    return results[:safe_limit]


def query_public_bbox(
    db: Session,
    tenant_id: uuid.UUID,
    min_lon: float,
    min_lat: float,
    max_lon: float,
    max_lat: float,
    category: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[Issue]:
    """Query approved public pins within bounding box using public_lat/public_lon only."""
    safe_limit = max(1, min(200, int(limit)))
    stmt = select(Issue).where(
        Issue.tenant_id == tenant_id,
        Issue.visibility == "public",
        Issue.status.in_(PUBLIC_VISIBLE_STATUSES),
        Issue.public_lat.is_not(None),
        Issue.public_lon.is_not(None),
        Issue.public_lat.between(min_lat, max_lat),
        Issue.public_lon.between(min_lon, max_lon),
    )
    if category:
        stmt = stmt.where(Issue.category == validate_category(category))
    if status:
        stmt = stmt.where(Issue.status == status)
    stmt = stmt.order_by(Issue.created_at.desc()).limit(safe_limit)
    return list(db.scalars(stmt).all())


def match_ward_for_point(
    db: Session, tenant_id: uuid.UUID, lat: float, lon: float
) -> tuple[Ward | None, bool]:
    """Assign ward by intersecting active ward polygons; flag boundary ambiguity."""
    wards = db.scalars(
        select(Ward).where(Ward.tenant_id == tenant_id, Ward.active.is_(True))
    ).all()
    if not wards:
        return None, True

    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    if dialect == "postgresql":
        rows = db.execute(
            text(
                """
                SELECT id,
                       ST_Distance(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) AS dist_m
                FROM wards
                WHERE tenant_id = :tenant_id
                  AND active = true
                  AND geom IS NOT NULL
                  AND ST_Covers(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography)
                """
            ),
            {"lon": lon, "lat": lat, "tenant_id": str(tenant_id)},
        ).fetchall()
        if not rows:
            return None, True
        matched_ids = [row[0] for row in rows]
        ward_map = {w.id: w for w in wards}
        matched_ward = ward_map.get(matched_ids[0])
        return matched_ward, len(matched_ids) > 1

    pt = Point(lon, lat)
    matches: list[tuple[Ward, float]] = []
    for ward in wards:
        try:
            poly = shape(ward.geojson)
        except Exception:
            continue
        if poly.covers(pt):
            boundary_dist = poly.exterior.distance(pt)
            matches.append((ward, boundary_dist))

    if not matches:
        return None, True
    if len(matches) > 1:
        # Multiple wards cover the boundary point -> flag ambiguous for moderator review
        return matches[0][0], True
    ward, boundary_dist = matches[0]
    ambiguous = boundary_dist <= _BOUNDARY_AMBIGUITY_DEG
    return ward, ambiguous
