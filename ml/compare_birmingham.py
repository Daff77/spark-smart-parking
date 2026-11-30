"""Eksperimen perbandingan akademis: dataset ML_Smart_Parking (Birmingham) vs model 1-slot proyek.

Skrip ini bersifat read-only terhadap artefak produksi (`instance/model-one/occupancy.joblib`
tidak diubah). Hasil evaluasi disimpan ke `instance/model-one/birmingham_comparison.json`.
"""

import argparse
import json
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

from .features import FEATURES, category, feature_row
from .train import simulate

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CLEAN_CSV = ROOT / "ML_Smart_Parking" / "ML_Smart_Parking" / "Preprocessing" / "01_dataset_clean.csv"
DEFAULT_V2_CSV = ROOT / "ML_Smart_Parking" / "ML_Smart_Parking" / "Preprocessing_v2" / "hasil_uji_v2.csv"
DEFAULT_V2_META = ROOT / "ML_Smart_Parking" / "ML_Smart_Parking" / "Preprocessing_v2" / "meta_smart_parking_v2.json"
DEFAULT_MODEL_ONE_EVAL = ROOT / "instance" / "model-one" / "evaluation.json"
DEFAULT_OUTPUT = ROOT / "instance" / "model-one" / "birmingham_comparison.json"


def summarize_metrics(y_true, y_pred, y_persist, labels):
    report = classification_report(
        y_true, y_pred, labels=labels, output_dict=True, zero_division=0
    )
    return {
        "samples": int(len(y_true)),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "persistence_accuracy": float(accuracy_score(y_true, y_persist)),
        "gain_over_persistence": float(
            accuracy_score(y_true, y_pred) - accuracy_score(y_true, y_persist)
        ),
        "macro_f1": float(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0)),
        "per_class": {
            lbl: {
                "precision": float(report[lbl]["precision"]),
                "recall": float(report[lbl]["recall"]),
                "f1": float(report[lbl]["f1-score"]),
                "support": int(report[lbl]["support"]),
            }
            for lbl in labels
        },
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=labels).tolist(),
    }


def evaluate_birmingham_v2(v2_csv, v2_meta):
    meta = json.loads(v2_meta.read_text(encoding="utf-8"))
    df = pd.read_csv(v2_csv)
    labels = meta["nama_kategori"]
    metrics = summarize_metrics(
        df["Kategori_Target"], df["Pred_RF"], df["Pred_Persistensi"], labels
    )
    return {
        "description": "Model asli ML_Smart_Parking v2 (Birmingham 30 lokasi, 11 fitur, 3 kelas K-Means)",
        "features": meta["fitur"],
        "hours_trained": meta["jam_latih"],
        "thresholds": meta["batas_kategori"],
        "labels": labels,
        **metrics,
    }


def build_one_slot_test_set(days=28, seed=42):
    settings = {
        "capacity": 1,
        "horizon_minutes": 30,
        "feature_window_minutes": 30,
        "available_minimum": 1,
    }
    history = simulate(days, capacity=1, seed=seed)
    ahead = settings["horizon_minutes"] // 5
    lookback = settings["feature_window_minutes"] // 5
    rows = []
    for i in range(lookback, len(history) - ahead):
        when, occupied, _, _ = history[i]
        recent = history[i - lookback + 1 : i + 1]
        feats = feature_row(
            when,
            occupied,
            sum(r[2] for r in recent),
            sum(r[3] for r in recent),
        )
        rows.append((when, feats, category(history[i + ahead][1], settings)))
    split = len(rows) * 4 // 5
    return rows[split:]


def prepare_birmingham_pairs(clean_csv):
    df = pd.read_csv(clean_csv)
    df["LastUpdated"] = pd.to_datetime(df["LastUpdated"])
    df = df.sort_values(["SystemCodeNumber", "LastUpdated"]).reset_index(drop=True)
    df["rate"] = (df["Occupancy"] / df["Capacity"]).clip(0.0, 1.0)
    df["prev_occ"] = df.groupby("SystemCodeNumber")["Occupancy"].shift(1)
    df["prev_time"] = df.groupby("SystemCodeNumber")["LastUpdated"].shift(1)
    df["next_rate"] = df.groupby("SystemCodeNumber")["rate"].shift(-1)
    df["next_time"] = df.groupby("SystemCodeNumber")["LastUpdated"].shift(-1)
    df["dt_prev_min"] = (df["LastUpdated"] - df["prev_time"]).dt.total_seconds() / 60.0
    df["dt_next_min"] = (df["next_time"] - df["LastUpdated"]).dt.total_seconds() / 60.0
    valid = df[
        df["dt_prev_min"].between(15.0, 45.0) & df["dt_next_min"].between(15.0, 45.0)
    ].copy()
    valid = valid.sort_values("LastUpdated").reset_index(drop=True)
    valid["hour"] = valid["LastUpdated"].dt.hour.astype(int)
    valid["weekday"] = valid["LastUpdated"].dt.dayofweek.astype(int)
    valid["delta"] = (valid["Occupancy"] - valid["prev_occ"]).astype(int)
    return valid


def run_birmingham_adaptation(valid_df, threshold, flow_mode, one_slot_test):
    """Latih RF dengan 5 fitur kontrak proyek dari data Birmingham yang dibinarisasi."""
    df = valid_df.copy()
    df["occupied_now"] = (df["rate"] >= threshold).astype(int)
    df["label_now"] = np.where(df["occupied_now"] == 1, "penuh", "tersedia")
    df["label_target"] = np.where(df["next_rate"] >= threshold, "penuh", "tersedia")

    if flow_mode == "raw_delta":
        df["entries"] = df["delta"].clip(lower=0)
        df["exits"] = (-df["delta"]).clip(lower=0)
    elif flow_mode == "binary_direction":
        df["entries"] = (df["delta"] > 0).astype(int)
        df["exits"] = (df["delta"] < 0).astype(int)
    else:
        raise ValueError(f"Unknown flow_mode: {flow_mode}")

    split_idx = len(df) * 4 // 5
    test_df = df.iloc[split_idx:].copy()
    test_start = test_df["LastUpdated"].iloc[0]
    train_df = df.iloc[:split_idx].copy()
    train_df = train_df[train_df["LastUpdated"] + timedelta(minutes=30) < test_start]

    feat_cols = list(FEATURES)
    model = RandomForestClassifier(
        n_estimators=120,
        min_samples_leaf=12,
        max_depth=9,
        random_state=42,
        n_jobs=1,
    )
    model.fit(train_df[feat_cols].values, train_df["label_target"].values)

    labels = ["tersedia", "penuh"]
    in_domain_pred = model.predict(test_df[feat_cols].values)
    in_domain = summarize_metrics(
        test_df["label_target"].values,
        in_domain_pred,
        test_df["label_now"].values,
        labels,
    )

    # Cross-domain test pada skenario uji 1-slot (keseluruhan, siang 08-16, malam 17-07)
    x_one = np.array([row[1] for row in one_slot_test])
    y_one = np.array([row[2] for row in one_slot_test])
    p_one = np.where(x_one[:, 2] == 1, "penuh", "tersedia")
    pred_one = model.predict(x_one)

    day_mask = (x_one[:, 0] >= 8) & (x_one[:, 0] <= 16)
    night_mask = ~day_mask

    # Probe spesifik kondisi malam (mis. pukul 23:00 WIB)
    probes = {}
    for name, vec in [
        ("malam_23_kosong", [23, 0, 0, 0, 0]),
        ("malam_23_terisi_baru_masuk", [23, 0, 1, 1, 0]),
        ("siang_10_kosong", [10, 1, 0, 0, 0]),
        ("siang_10_terisi", [10, 1, 1, 1, 0]),
    ]:
        probs = model.predict_proba([vec])[0]
        probes[name] = {
            "input": dict(zip(FEATURES, vec)),
            "predicted": str(model.predict([vec])[0]),
            "probabilities": {
                str(cls): round(float(score), 4) for cls, score in zip(model.classes_, probs)
            },
        }

    return {
        "threshold_rate": threshold,
        "flow_mode": flow_mode,
        "train_samples": int(len(train_df)),
        "test_samples": int(len(test_df)),
        "purged_samples": int(split_idx - len(train_df)),
        "train_period": [
            train_df["LastUpdated"].iloc[0].isoformat(),
            train_df["LastUpdated"].iloc[-1].isoformat(),
        ],
        "test_period": [
            test_df["LastUpdated"].iloc[0].isoformat(),
            test_df["LastUpdated"].iloc[-1].isoformat(),
        ],
        "in_domain_birmingham": in_domain,
        "cross_domain_one_slot_all_24h": summarize_metrics(y_one, pred_one, p_one, labels),
        "cross_domain_one_slot_day_08_16": summarize_metrics(
            y_one[day_mask], pred_one[day_mask], p_one[day_mask], labels
        ),
        "cross_domain_one_slot_night_17_07": summarize_metrics(
            y_one[night_mask], pred_one[night_mask], p_one[night_mask], labels
        ),
        "live_probes": probes,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Perbandingan akademis dataset ML_Smart_Parking (Birmingham) vs model 1-slot proyek"
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    valid_pairs = prepare_birmingham_pairs(DEFAULT_CLEAN_CSV)
    one_slot_test = build_one_slot_test_set(days=28, seed=42)
    v2_meta = json.loads(DEFAULT_V2_META.read_text(encoding="utf-8"))
    kmeans_high_threshold = float(v2_meta["batas_kategori"][1])

    model_one_eval = json.loads(DEFAULT_MODEL_ONE_EVAL.read_text(encoding="utf-8"))
    results = {
        "dataset_audit": {
            "source_file": str(DEFAULT_CLEAN_CSV.relative_to(ROOT)),
            "valid_30m_pairs": int(len(valid_pairs)),
            "unique_lots": int(valid_pairs["SystemCodeNumber"].nunique()),
            "capacity_min": int(valid_pairs["Capacity"].min()),
            "capacity_median": float(valid_pairs["Capacity"].median()),
            "capacity_max": int(valid_pairs["Capacity"].max()),
            "hours_present": sorted(valid_pairs["hour"].unique().tolist()),
            "exact_0_or_100_pct_rows": int(
                ((valid_pairs["rate"] == 0.0) | (valid_pairs["rate"] >= 1.0)).sum()
            ),
            "exact_0_or_100_pct_share": round(
                float(((valid_pairs["rate"] == 0.0) | (valid_pairs["rate"] >= 1.0)).mean()), 5
            ),
        },
        "model_a_project_one_slot": {
            "description": "Model aktif 1-slot proyek (simulasi 28 hari, 24 jam Asia/Jakarta, 5 fitur)",
            "accuracy": model_one_eval["accuracy"],
            "persistence_accuracy": model_one_eval["persistence_accuracy"],
            "gain_over_persistence": model_one_eval["accuracy"] - model_one_eval["persistence_accuracy"],
            "macro_f1": model_one_eval["classification_report"]["macro avg"]["f1-score"],
            "test_samples": model_one_eval["test_samples"],
            "confusion_matrix": model_one_eval["confusion_matrix"],
        },
        "model_b_birmingham_v2_original": evaluate_birmingham_v2(DEFAULT_V2_CSV, DEFAULT_V2_META),
        "model_c_adaptations": {
            "kmeans_high_raw_delta": run_birmingham_adaptation(
                valid_pairs,
                threshold=kmeans_high_threshold,
                flow_mode="raw_delta",
                one_slot_test=one_slot_test,
            ),
            "kmeans_high_binary_flow": run_birmingham_adaptation(
                valid_pairs,
                threshold=kmeans_high_threshold,
                flow_mode="binary_direction",
                one_slot_test=one_slot_test,
            ),
            "strict_85_binary_flow": run_birmingham_adaptation(
                valid_pairs,
                threshold=0.85,
                flow_mode="binary_direction",
                one_slot_test=one_slot_test,
            ),
        },
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("=== RINGKASAN PERBANDINGAN AKADEMIS ===")
    a = results["model_a_project_one_slot"]
    b = results["model_b_birmingham_v2_original"]
    print(f"Model A (Proyek 1-Slot, 5 fitur, 24j)      : Acc={a['accuracy']:.4f} | Persist={a['persistence_accuracy']:.4f} | Macro-F1={a['macro_f1']:.4f}")
    print(f"Model B (Birmingham v2 asli, 11 fitur, 3k) : Acc={b['accuracy']:.4f} | Persist={b['persistence_accuracy']:.4f} | Macro-F1={b['macro_f1']:.4f}")
    for name, exp in results["model_c_adaptations"].items():
        ind = exp["in_domain_birmingham"]
        c24 = exp["cross_domain_one_slot_all_24h"]
        cday = exp["cross_domain_one_slot_day_08_16"]
        cnight = exp["cross_domain_one_slot_night_17_07"]
        print(f"\nModel C [{name}] (threshold={exp['threshold_rate']:.4f}, flow={exp['flow_mode']}):")
        print(f"  In-domain Birmingham (08-16) : Acc={ind['accuracy']:.4f} | Persist={ind['persistence_accuracy']:.4f} | Macro-F1={ind['macro_f1']:.4f}")
        print(f"  Cross-domain 1-slot (24 jam) : Acc={c24['accuracy']:.4f} | Persist={c24['persistence_accuracy']:.4f} | Macro-F1={c24['macro_f1']:.4f}")
        print(f"  Cross-domain 1-slot (08-16)  : Acc={cday['accuracy']:.4f} | Persist={cday['persistence_accuracy']:.4f} | Macro-F1={cday['macro_f1']:.4f}")
        print(f"  Cross-domain 1-slot (17-07)  : Acc={cnight['accuracy']:.4f} | Persist={cnight['persistence_accuracy']:.4f} | Macro-F1={cnight['macro_f1']:.4f}")
        print(f"  Probe malam 23:00 terisi     : {exp['live_probes']['malam_23_terisi_baru_masuk']}")
    print(f"\nLaporan lengkap tersimpan di: {args.output}")


if __name__ == "__main__":
    main()
