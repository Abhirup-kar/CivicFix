"""Cross-dialect SQLAlchemy spatial types (PostGIS Geography on PostgreSQL, WKT/GeoJSON Text on SQLite)."""

from typing import Any
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator


class GeoPointType(TypeDecorator):
    """WGS84 Point geography column supporting PostGIS and SQLite fallback."""

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            from geoalchemy2 import Geography

            return dialect.type_descriptor(
                Geography(geometry_type="POINT", srid=4326)
            )
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: Any, dialect) -> str | None:
        if value is None:
            return None
        if isinstance(value, (tuple, list)) and len(value) == 2:
            lon, lat = float(value[0]), float(value[1])
            return f"SRID=4326;POINT({lon} {lat})"
        return str(value)

    def process_result_value(self, value: Any, dialect) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        try:
            from geoalchemy2.shape import to_shape

            return to_shape(value).wkt
        except Exception:
            return str(value)


class GeoPolygonType(TypeDecorator):
    """WGS84 Polygon geography column supporting PostGIS and SQLite fallback."""

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            from geoalchemy2 import Geography

            return dialect.type_descriptor(
                Geography(geometry_type="POLYGON", srid=4326)
            )
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: Any, dialect) -> str | None:
        if value is None:
            return None
        return str(value)

    def process_result_value(self, value: Any, dialect) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        try:
            from geoalchemy2.shape import to_shape

            return to_shape(value).wkt
        except Exception:
            return str(value)
