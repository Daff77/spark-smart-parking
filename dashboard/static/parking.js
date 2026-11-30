const byId = (id) => document.getElementById(id);
const labels = { tersedia: "Tersedia", hampir_penuh: "Hampir Penuh", penuh: "Penuh" };
const deviceLabels = {
  awaiting_device: "Menunggu data gerbang",
  stale: "Data parkir tidak terbaru. Angka menunjukkan catatan terakhir.",
  out_of_sync: "Data gerbang belum sinkron. Angka menunjukkan catatan terakhir.",
  online: "Data gerbang terbaru",
};
const time = new Intl.DateTimeFormat("id-ID", {
  timeZone: "Asia/Jakarta", dateStyle: "short", timeStyle: "medium",
});
const percent = new Intl.NumberFormat("id-ID", { style: "percent" });
let slotsKey;

function write(id, value) {
  const node = byId(id);
  if (node.textContent !== value) node.textContent = value;
}

function display(data) {
  write("connection", "Server online");
  write("device", deviceLabels[data.device.state]);
  byId("device").classList.toggle("warning", ["stale", "out_of_sync"].includes(data.device.state));
  for (const key of ["available", "occupied", "capacity"]) {
    write(key, String(data[key] ?? "–"));
  }
  write("gate", { Open: "Buka", Closed: "Tutup" }[data.gate] ?? "–");
  const key = `${data.capacity}/${data.occupied}`;
  if (slotsKey !== key) {
    const items = [];
    for (let i = 0; data.occupied !== null && i < data.capacity; i++) {
      const item = document.createElement("li");
      item.className = i < data.occupied ? "occupied" : "free";
      item.textContent = i < data.occupied ? "Terisi" : "Kosong";
      items.push(item);
    }
    byId("slots").replaceChildren(...items);
    slotsKey = key;
  }
  write("last-seen", data.device.last_seen_at
    ? `Kontak terakhir dengan gerbang ${time.format(new Date(data.device.last_seen_at))} WIB`
    : "");
  const prediction = data.prediction;
  write("horizon", String(prediction.horizon_minutes));
  const ready = prediction.state === "ready";
  write("prediction", ready ? labels[prediction.category] :
    prediction.reason === "warming_up"
      ? `Menunggu riwayat gerbang selama ${prediction.feature_window_minutes} menit.` :
    "Prediksi belum tersedia.");
  byId("prediction-source").hidden = !ready || prediction.source !== "simulasi";
  write("prediction-source", prediction.demo
    ? "Model dari data simulasi. Mode demo tanpa waktu tunggu."
    : "Model dari data simulasi.");
  byId("probabilities").hidden = !ready;
  byId("prediction-time").hidden = !ready;
  if (ready) {
    const supported = Object.entries(labels).filter(([code]) => code in prediction.probabilities);
    byId("probabilities").replaceChildren(...supported.map(([code, label]) => {
      const item = document.createElement("li");
      item.textContent = `${label} ${percent.format(prediction.probabilities[code])}`;
      return item;
    }));
    const updated = time.format(new Date(prediction.updated_at));
    const target = time.format(new Date(prediction.target_at));
    write("prediction-time", `Diperbarui ${updated} WIB. Perkiraan untuk ${target} WIB.`);
  }
}

async function poll() {
  const configured = Number(document.body.dataset.poll) * 1000;
  const interval = Math.max(100, Math.min(150, Number.isFinite(configured) && configured > 0 ? configured : 150));
  const started = performance.now();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), Math.max(2000, interval));
  try {
    const response = await fetch("/status", { signal: controller.signal, cache: "no-store" });
    if (!response.ok) throw new Error("Status tidak tersedia");
    display(await response.json());
  } catch {
    write("connection", "Koneksi ke Server Terputus");
    write("device", slotsKey && byId("slots").childElementCount
      ? "Status parkir belum bisa diperbarui. Angka menunjukkan catatan terakhir."
      : "Status parkir belum bisa dimuat.");
    byId("device").classList.add("warning");
    write("prediction", "Prediksi belum tersedia.");
    byId("prediction-source").hidden = true;
    byId("probabilities").hidden = true;
    byId("prediction-time").hidden = true;
  } finally {
    clearTimeout(timeout);
    setTimeout(poll, Math.max(0, interval - (performance.now() - started)));
  }
}

poll();
