from zoneinfo import ZoneInfo

JAKARTA = ZoneInfo("Asia/Jakarta")
CLASSES = ("tersedia", "hampir_penuh", "penuh")
FEATURES = ("hour", "weekday", "occupied_now", "entries", "exits")
MODEL_SETTINGS = ("capacity", "horizon_minutes", "feature_window_minutes", "available_minimum")


def feature_row(when, occupied, entries, exits):
    local = when.astimezone(JAKARTA)
    return [local.hour, local.weekday(), occupied, entries, exits]


def category(occupied, settings):
    remaining = settings["capacity"] - occupied
    if remaining == 0:
        return "penuh"
    return "tersedia" if remaining >= settings["available_minimum"] else "hampir_penuh"
