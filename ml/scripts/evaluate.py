"""Evaluate held-out test metrics, negative false-suggestion rate, and lighting/location slices."""

import argparse
import csv
import json
from pathlib import Path

from infer import suggest


def evaluate(
    weights: str,
    data_yaml: str,
    manifest_csv: str,
    threshold: float,
    images_root: str,
) -> dict:
    from ultralytics import YOLO

    model = YOLO(weights)
    metrics = model.val(data=data_yaml, split="test", conf=threshold)

    summary = {
        "threshold": threshold,
        "precision": float(metrics.box.mp),
        "recall": float(metrics.box.mr),
        "mAP50": float(metrics.box.map50),
        "mAP50_95": float(metrics.box.map),
        "per_class_ap50": [float(v) for v in getattr(metrics.box, "ap50", [])],
        "negative_false_suggestions": 0,
        "negative_total": 0,
        "by_lighting": {},
    }

    manifest_path = Path(manifest_csv)
    if manifest_path.is_file():
        with manifest_path.open("r", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("split") != "test":
                    continue
                img_path = Path(images_root) / "test" / row["image_id"]
                if not img_path.is_file():
                    continue
                pred = suggest(str(img_path), weights=weights, threshold=threshold, model=model)
                lighting = row.get("lighting") or "unknown"
                bucket = summary["by_lighting"].setdefault(lighting, {"total": 0, "predicted": 0})
                bucket["total"] += 1
                if not pred["abstained"]:
                    bucket["predicted"] += 1
                if row.get("is_negative", "").lower() == "true":
                    summary["negative_total"] += 1
                    if not pred["abstained"]:
                        summary["negative_false_suggestions"] += 1

    print(json.dumps(summary, indent=2))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate CivicFix detector on held-out test set")
    parser.add_argument("--weights", required=True)
    parser.add_argument("--data", default="ml/dataset/data.yaml")
    parser.add_argument("--manifest", default="ml/dataset/manifest.csv")
    parser.add_argument("--images-root", default="ml/dataset/images")
    parser.add_argument("--threshold", type=float, default=0.65)
    args = parser.parse_args()
    evaluate(args.weights, args.data, args.manifest, args.threshold, args.images_root)


if __name__ == "__main__":
    main()
