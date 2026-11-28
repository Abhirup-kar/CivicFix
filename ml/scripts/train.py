"""Train a baseline CivicFix object detection model using Ultralytics YOLO."""

import argparse
from pathlib import Path


def train(data_yaml: str, weights: str, epochs: int, imgsz: int, seed: int, project: str) -> Path:
    from ultralytics import YOLO

    model = YOLO(weights)
    results = model.train(
        data=data_yaml,
        epochs=epochs,
        imgsz=imgsz,
        seed=seed,
        project=project,
    )
    save_dir = Path(getattr(results, "save_dir", Path(project) / "train"))
    best_weights = save_dir / "weights" / "best.pt"
    print(f"Training completed. Best checkpoint: {best_weights}")
    return best_weights


def main() -> None:
    parser = argparse.ArgumentParser(description="Train CivicFix baseline detector")
    parser.add_argument("--data", default="ml/dataset/data.yaml")
    parser.add_argument("--weights", default="baseline.pt")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--project", default="ml/runs/detect")
    args = parser.parse_args()
    train(args.data, args.weights, args.epochs, args.imgsz, args.seed, args.project)


if __name__ == "__main__":
    main()
