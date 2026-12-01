import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

SETTINGS = json.loads(
    (Path(__file__).parent / "config" / "parking.json").read_text(encoding="utf-8")
)


def request(url, payload=None):
    req = Request(url) if payload is None else Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    for attempt in range(4):
        try:
            with urlopen(req, timeout=3) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code < 500 or attempt == 3:
                raise RuntimeError(f"HTTP {exc.code} {exc.read().decode()}") from exc
        except (URLError, TimeoutError):
            if attempt == 3:
                raise
        time.sleep(0.5)


def simulate(url, events, interval):
    status = request(url + "/status")
    if status["device"]["state"] == "out_of_sync":
        raise RuntimeError("Status gerbang belum sinkron. Gunakan basis data demo baru.")
    device_id = status["device"]["id"]
    capacity = status["capacity"]
    available = capacity if status["available"] is None else status["available"]
    sequence = status["last_event_seq"] or 0
    boot = time.time_ns() // 1_000
    heartbeat_seq = 0

    def payload(kind, gate):
        return {
            "type": kind, "device_id": device_id, "event_seq": sequence,
            "occurred_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "available": available, "gate": gate,
        }

    def heartbeat(gate="Closed"):
        nonlocal heartbeat_seq
        heartbeat_seq += 1
        request(url + "/event", {
            **payload("heartbeat", gate), "boot_seq": boot,
            "heartbeat_seq": heartbeat_seq, "journal_state": "ok",
        })

    heartbeat()
    while True:
        for kind in events:
            if (kind == "masuk" and available == 0) or (kind == "keluar" and available == capacity):
                print(f"{kind} dilewati, sisa slot {available}/{capacity}", flush=True)
                continue
            heartbeat("Open")
            time.sleep(2)
            available += -1 if kind == "masuk" else 1
            sequence += 1
            result = request(url + "/event", {
                **payload(kind, "Closed"), "event_id": f"{device_id}-{sequence}",
            })
            heartbeat()
            print(f'{result["event_id"]} {kind}, sisa slot {available}/{capacity}', flush=True)
            time.sleep(interval)
        if not events:
            time.sleep(SETTINGS["heartbeat_seconds"])
            heartbeat()
        else:
            return


def main():
    parser = argparse.ArgumentParser(description="Simulator gerbang Smart Parking")
    parser.add_argument("--url", default="http://127.0.0.1:5000")
    parser.add_argument("--interval", type=float, default=1)
    parser.add_argument("--events", nargs="+", choices=("masuk", "keluar"))
    parser.add_argument("--heartbeat-only", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.interval <= SETTINGS["heartbeat_seconds"] - 2:
        parser.error("--interval harus berada dalam batas interval heartbeat")
    if args.heartbeat_only and args.events:
        parser.error("Pilih --heartbeat-only atau --events")
    capacity = SETTINGS["capacity"]
    events = [] if args.heartbeat_only else args.events or (
        ["masuk"] * (capacity + 1) + ["keluar"] * capacity
    )
    try:
        simulate(args.url.rstrip("/"), events, args.interval)
    except KeyboardInterrupt:
        print("Simulator dihentikan.")
    except (RuntimeError, URLError, TimeoutError) as exc:
        parser.exit(1, f"Simulator gagal: {exc}\n")


if __name__ == "__main__":
    main()
