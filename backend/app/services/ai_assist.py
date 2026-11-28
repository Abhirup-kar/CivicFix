"""Optional AI category suggestion wrapper with timeout and abstention."""

import asyncio
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import time
from typing import Any, Callable

from PIL import Image

from app.core.config import Settings

SUPPORTED_AI_CATEGORIES = {"pothole", "garbage"}


@dataclass(frozen=True)
class AISuggestionResult:
    status: str
    abstained: bool
    suggestions: list[dict[str, Any]]
    model_version: str
    latency_ms: int
    recommended_category: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "abstained": self.abstained,
            "recommended_category": self.recommended_category,
            "suggestions": self.suggestions,
            "model_version": self.model_version,
            "latency_ms": self.latency_ms,
        }


def _run_local_yolo(
    image_bytes: bytes, model_path: str, threshold: float
) -> list[dict[str, Any]]:
    """Run Ultralytics YOLO prediction if installed and model checkpoint exists."""
    from ultralytics import YOLO  # Optional ML dependency

    model = YOLO(model_path)
    with Image.open(BytesIO(image_bytes)) as im:
        rgb = im.convert("RGB")
        result = model.predict(rgb, conf=threshold, verbose=False)[0]
    detections: list[dict[str, Any]] = []
    for box in result.boxes:
        cls_name = str(result.names[int(box.cls.item())]).lower()
        conf = float(box.conf.item())
        if cls_name in SUPPORTED_AI_CATEGORIES and conf >= threshold:
            detections.append(
                {
                    "category": cls_name,
                    "confidence": round(conf, 4),
                    "box": [round(float(v), 2) for v in box.xyxy[0].tolist()],
                }
            )
    return detections


async def suggest_category(
    image_bytes: bytes,
    settings: Settings,
    predictor: Callable[[bytes, str, float], list[dict[str, Any]]] | None = None,
) -> AISuggestionResult:
    """Suggest issue category asynchronously; abstain safely when unavailable or low confidence."""
    started = time.perf_counter()
    model_path = settings.ai_model_path
    model_version = Path(model_path).name if model_path else "unconfigured"

    if predictor is None and (not model_path or not Path(model_path).is_file()):
        elapsed = int((time.perf_counter() - started) * 1000)
        return AISuggestionResult(
            status="manual_review_required",
            abstained=True,
            suggestions=[],
            model_version="unavailable",
            latency_ms=elapsed,
            recommended_category=None,
        )

    fn = predictor or _run_local_yolo
    try:
        raw_detections = await asyncio.wait_for(
            asyncio.to_thread(
                fn,
                image_bytes,
                model_path or "injected-model",
                settings.ai_confidence_threshold,
            ),
            timeout=settings.ai_timeout_seconds,
        )
    except Exception:
        elapsed = int((time.perf_counter() - started) * 1000)
        return AISuggestionResult(
            status="manual_review_required",
            abstained=True,
            suggestions=[],
            model_version=model_version,
            latency_ms=elapsed,
            recommended_category=None,
        )

    elapsed = int((time.perf_counter() - started) * 1000)
    confident = [
        d
        for d in raw_detections
        if float(d.get("confidence", 0.0)) >= settings.ai_confidence_threshold
        and str(d.get("category", "")).lower() in SUPPORTED_AI_CATEGORIES
    ]
    if not confident:
        return AISuggestionResult(
            status="manual_review_required",
            abstained=True,
            suggestions=[],
            model_version=model_version,
            latency_ms=elapsed,
            recommended_category=None,
        )

    confident.sort(key=lambda d: float(d["confidence"]), reverse=True)
    return AISuggestionResult(
        status="suggested",
        abstained=False,
        suggestions=confident,
        model_version=model_version,
        latency_ms=elapsed,
        recommended_category=str(confident[0]["category"]).lower(),
    )
