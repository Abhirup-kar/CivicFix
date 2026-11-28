"""Single-image inference helper with confidence threshold abstention."""

import argparse
import json
from typing import Any


def suggest(
    image_path: str,
    weights: str = "ml/runs/detect/train/weights/best.pt",
    threshold: float = 0.65,
    model: Any = None,
) -> dict:
    """Return confident detections or abstain with 'manual review required'."""
    if model is None:
        from ultralytics import YOLO

        model = YOLO(weights)

    result = model.predict(image_path, conf=threshold, verbose=False)[0]
    detections = [
        {
            "category": result.names[int(b.cls.item())],
            "confidence": round(float(b.conf.item()), 4),
            "box": [round(float(v), 2) for v in b.xyxy[0].tolist()],
        }
        for b in result.boxes
        if float(b.conf.item()) >= threshold
    ]
    if not detections:
        return {
            "status": "manual review required",
            "abstained": True,
            "suggestions": [],
        }
    detections.sort(key=lambda d: d["confidence"], reverse=True)
    return {
        "status": "suggested",
        "abstained": False,
        "suggestions": detections,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CivicFix image category suggestion")
    parser.add_argument("--image", required=True)
    parser.add_argument("--weights", default="ml/runs/detect/train/weights/best.pt")
    parser.add_argument("--threshold", type=float, default=0.65)
    args = parser.parse_args()
    print(json.dumps(suggest(args.image, args.weights, args.threshold), indent=2))


if __name__ == "__main__":
    main()
