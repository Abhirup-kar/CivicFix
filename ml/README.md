# CivicFix ML Pipeline & Dataset Design

> **AI assists reporting, not municipal decision-making.**
> Computer vision suggests optional issue categories to citizens and moderators; it never verifies physical danger, water depth, pothole depth, whether a streetlight works, or repair completion.

## 1. Category Scope & Limitations

| Category | Approach | Explicit Limitations |
| :--- | :--- | :--- |
| `pothole` | Object detection (`YOLO`) | Depth and danger cannot reliably be inferred from a single 2D photo. |
| `garbage` | Object detection (`YOLO`) | Must distinguish uncollected litter from scheduled collection points; relies on staff review. |
| `broken_streetlight` | Out of initial detector scope | Vision can find a pole, not whether the lamp illuminates at night; relies on citizen report & pole number. |
| `waterlogging` | Deferred / manual | Do not estimate safe floodwater depth from photographs. |
| `other` / negatives | Clean-road & unrelated negatives | Low confidence abstains and returns `"manual_review_required"`. |

## 2. Dataset Plan & Manifest Rules

1. **Consent & Licensing**: Collect consented local pilot photos plus appropriately licensed external datasets (e.g., review Road Damage Dataset **RDD2022** class mapping and license before ingestion).
2. **Spatial / Session Split**: Split strictly by street, ward/location group, or collection session — **never** random frames — and deduplicate near-identical frames across `train` (70%), `val` (15%), and held-out `test` (15%).
3. **Privacy Pre-cleaning**: Strip EXIF/GPS metadata and blur/remove faces and vehicle license plates before storing images in `ml/dataset/images/`.
4. **Manifest Tracking**: Every dataset image must be recorded in `ml/dataset/manifest.csv` with origin, license, consent ID, location group, split, label revision, lighting condition, and negative flag.
5. **Initial Target**: 500–1,000 labelled images across `pothole`, `garbage`, and negative examples (planning target only, not production accuracy evidence).
6. **Licensing Check**: Install `ml/requirements.txt` in a **separate** ML environment and review Ultralytics AGPL/commercial licensing terms before redistributing models.

## 3. Running Training, Evaluation & Inference

```bash
python -m venv ml/.venv && source ml/.venv/bin/activate
pip install -r ml/requirements.txt

# Train baseline detector
python ml/scripts/train.py --data ml/dataset/data.yaml --weights yolov8n.pt --epochs 50

# Freeze validation threshold, then evaluate held-out test split + negative false-suggestion rate
python ml/scripts/evaluate.py --weights ml/runs/detect/train/weights/best.pt --data ml/dataset/data.yaml --manifest ml/dataset/manifest.csv --threshold 0.65

# Run single-image inference with abstention
python ml/scripts/infer.py --weights ml/runs/detect/train/weights/best.pt --image path/to/sample.jpg --threshold 0.65
```
