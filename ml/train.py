import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from random import Random

import joblib
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

from .features import FEATURES, JAKARTA, MODEL_SETTINGS, category, feature_row, occupancy_classes

ROOT = Path(__file__).resolve().parents[1]


def simulate(days, capacity, seed):
    random = Random(seed)
    start = datetime(2026, 9, 7, tzinfo=JAKARTA)
    occupied = 0
    history = []
    for step in range(days * 288):
        when = start + timedelta(minutes=5 * step)
        hour = when.hour
        if when.weekday() >= 5 or hour < 7 or hour >= 18:
            target = 0
        elif hour < 9 or 11 <= hour < 13 or hour >= 16:
            target = capacity - 1
        else:
            target = capacity
        entries = exits = 0
        roll = random.random()
        if ((occupied < target and roll < 0.50)
                or (occupied == target < capacity and roll < 0.012)):
            occupied += 1
            entries = 1
        elif ((occupied > target and roll < 0.50)
              or (occupied == target > 0 and roll > 0.982)):
            occupied -= 1
            exits = 1
        history.append((when, occupied, entries, exits))
    return history


def train(days, output):
    settings = json.loads((ROOT / "config" / "parking.json").read_text(encoding="utf-8"))
    horizon = settings["horizon_minutes"]
    classes = occupancy_classes(settings)
    window = settings["feature_window_minutes"]
    if horizon < 5 or window < 5 or horizon % 5 or window % 5:
        raise ValueError("Horizon dan jendela fitur harus kelipatan 5 menit")
    ahead, lookback = horizon // 5, window // 5
    history = simulate(days, settings["capacity"], seed=42)
    rows = []
    for i in range(lookback, len(history) - ahead):
        when, occupied, _, _ = history[i]
        recent = history[i - lookback + 1:i + 1]
        features = feature_row(when, occupied, sum(r[2] for r in recent),
                               sum(r[3] for r in recent))
        rows.append((when, features, category(history[i + ahead][1], settings)))
    split = len(rows) * 4 // 5
    test = rows[split:]
    training = [row for row in rows[:split]
                if row[0] + timedelta(minutes=horizon) < test[0][0]]
    model = RandomForestClassifier(n_estimators=120, min_samples_leaf=12,
                                   max_depth=9, random_state=42, n_jobs=1)
    model.fit([row[1] for row in training], [row[2] for row in training])
    actual = [row[2] for row in test]
    predicted = model.predict([row[1] for row in test])
    metadata = {
        "source": "simulasi", "days": days, "seed": 42, "sample_minutes": 5,
        "settings": {key: settings[key] for key in MODEL_SETTINGS},
        "features": list(FEATURES), "sklearn_version": sklearn.__version__,
        "timezone": JAKARTA.key, "labels": list(classes),
        "training_samples": len(training), "test_samples": len(test),
        "purged_samples": split - len(training),
        "training_start": training[0][0].isoformat(), "training_end": training[-1][0].isoformat(),
        "test_start": test[0][0].isoformat(), "test_end": test[-1][0].isoformat(),
        "accuracy": accuracy_score(actual, predicted),
        "persistence_accuracy": accuracy_score(
            actual, [category(row[1][2], settings) for row in test]
        ),
        "classification_report": classification_report(
            actual, predicted, labels=classes, output_dict=True, zero_division=0
        ),
        "confusion_matrix": confusion_matrix(actual, predicted, labels=classes).tolist(),
    }
    if set(model.classes_) != set(classes) or any(
        metadata["classification_report"][label]["support"] == 0 for label in classes
    ):
        raise ValueError("Semua kelas kapasitas yang dikonfigurasi harus hadir pada data latih dan uji")
    output.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "metadata": metadata}, output / "occupancy.joblib")
    report = json.dumps(metadata, indent=2)
    (output / "evaluation.json").write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Latih Random Forest dari data simulasi")
    parser.add_argument("--days", type=int, default=28)
    parser.add_argument("--output", type=Path, default=ROOT / "instance" / "model")
    args = parser.parse_args()
    if args.days < 7:
        parser.error("Gunakan minimal 7 hari")
    train(args.days, args.output)
