from datetime import timedelta

import joblib
import sklearn
from sklearn.ensemble import RandomForestClassifier

from ml.features import FEATURES, MODEL_SETTINGS, feature_row, occupancy_classes


class OccupancyPrediction:
    def __init__(self, path, settings, logger, demo=False):
        self.settings = settings
        self.logger = logger
        self.demo = demo
        self.model = None
        self.source = None
        self.load_state = "model_not_configured"
        self.invalidate()
        if path.exists():
            try:
                bundle = joblib.load(path)
                meta = bundle["metadata"]
                expected = {key: settings[key] for key in MODEL_SETTINGS}
                model = bundle["model"]
                if (meta["settings"] != expected or meta["features"] != list(FEATURES)
                        or meta["sklearn_version"] != sklearn.__version__
                        or not isinstance(model, RandomForestClassifier)
                        or set(model.classes_) != set(occupancy_classes(settings))):
                    raise ValueError("Metadata atau kelas model tidak cocok")
                self.source = meta["source"]
                self.model = model
                self.load_state = "loaded"
            except Exception:
                self.load_state = "model_invalid"
                logger.exception("Model okupansi gagal dimuat")

    def invalidate(self):
        self.observed_since = None
        self.cached = None
        self.version = None

    def result(self, db, state, device, occupied, now):
        horizon = self.settings["horizon_minutes"]
        window = timedelta(minutes=self.settings["feature_window_minutes"])
        unavailable = {
            "state": "unavailable", "category": None, "probabilities": None,
            "updated_at": None, "target_at": None, "horizon_minutes": horizon,
            "source": self.source, "demo": self.demo,
            "feature_window_minutes": self.settings["feature_window_minutes"],
        }
        if device != "online":
            self.invalidate()
            return dict(unavailable, reason="device_unavailable")
        if self.model is None:
            return dict(unavailable, reason=self.load_state)
        if self.observed_since is None:
            self.observed_since = now
        if not self.demo and now - self.observed_since < window:
            return dict(unavailable, reason="warming_up")
        version = state["event_seq"]
        if (self.cached is not None and self.version == version
                and (now - self.cached[0]).total_seconds()
                < self.settings["prediction_refresh_seconds"]):
            return self.cached[1]

        counts = db.execute(
            """SELECT type, COUNT(*) FROM vehicle_events
               WHERE device_id=? AND julianday(occurred_at) > julianday(?)
               AND julianday(occurred_at) <= julianday(?) GROUP BY type""",
            (state["device_id"], (now - window).isoformat(), now.isoformat()),
        ).fetchall()
        recent = dict(counts)
        features = feature_row(now, occupied, recent.get("masuk", 0), recent.get("keluar", 0))
        try:
            scores = self.model.predict_proba([features])[0]
            probabilities = {code: float(score) for code, score in zip(self.model.classes_, scores)}
            result = dict(
                unavailable, state="ready", category=max(probabilities, key=probabilities.get),
                probabilities=probabilities, updated_at=now.isoformat(),
                target_at=(now + timedelta(minutes=horizon)).isoformat(),
            )
        except Exception:
            self.logger.exception("Inferensi okupansi gagal")
            result = dict(unavailable, reason="inference_failed")
        self.version = version
        self.cached = (now, result)
        return result
