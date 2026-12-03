const byId = (id) => document.getElementById(id);

const labels = {
  tersedia: "Tersedia",
  hampir_penuh: "Hampir Penuh",
  penuh: "Penuh",
};

const barTone = {
  tersedia: "ok",
  hampir_penuh: "warn",
  penuh: "bad",
};

const deviceLabels = {
  awaiting_device: "Menunggu data gerbang",
  stale: "Data parkir tidak terbaru. Angka menunjukkan catatan terakhir.",
  out_of_sync: "Data gerbang belum sinkron. Angka menunjukkan catatan terakhir.",
  online: "Data gerbang terbaru",
};

const viewMeta = [
  { id: "v-overview", title: "Ketersediaan Parkir" },
  { id: "v-ml", title: "Prediksi Okupansi ML" },
  { id: "v-flow", title: "Alur & Telemetri Sensor" },
];

const timeFmt = new Intl.DateTimeFormat("id-ID", {
  timeZone: "Asia/Jakarta",
  dateStyle: "short",
  timeStyle: "medium",
});

const shortTimeFmt = new Intl.DateTimeFormat("id-ID", {
  timeZone: "Asia/Jakarta",
  timeStyle: "medium",
});

const percentFmt = new Intl.NumberFormat("id-ID", { style: "percent" });

let activeTab = 0;
let slotsKey = null;
let prevSnapshot = null;
let activityEntries = [];
let pollTimer = null;

function write(id, value) {
  const node = byId(id);
  if (node && node.textContent !== value) node.textContent = value;
}

function showGateStatus(prefix, status) {
  write(`${prefix}-status`, { Open: "Buka", Closed: "Tutup" }[status] ?? "Status tidak tersedia");
  byId(`${prefix}-status`)?.classList.toggle("is-open", status === "Open");
}

/* ============================================================================
   CamHub Navigation: Sliding Pill Tabs + Left Floating Dock
   ============================================================================ */
function movePill() {
  const track = byId("track");
  const pill = byId("pill");
  if (!track || !pill) return;
  const active = track.querySelector('.tab[aria-current="page"]');
  if (!active) return;
  pill.style.width = `${active.offsetWidth}px`;
  pill.style.transform = `translateX(${active.offsetLeft}px)`;
}

function goTab(index) {
  const idx = Math.max(0, Math.min(viewMeta.length - 1, Number(index) || 0));
  activeTab = idx;
  viewMeta.forEach((meta, i) => {
    const view = byId(meta.id);
    if (view) view.hidden = i !== idx;
  });
  document.querySelectorAll("[data-go]").forEach((btn) => {
    const isMatch = Number(btn.dataset.go) === idx;
    if (btn.classList.contains("tab") || btn.classList.contains("dock__btn")) {
      if (isMatch) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    }
  });
  write("view-title", viewMeta[idx].title);
  requestAnimationFrame(movePill);
}

/* ============================================================================
   CamHub Theme Switcher with Circular Reveal View Transition
   ============================================================================ */
function toggleTheme(originEl) {
  const root = document.documentElement;
  const nextIsLight = root.getAttribute("data-theme") !== "light";
  const apply = () => {
    if (nextIsLight) root.setAttribute("data-theme", "light");
    else root.removeAttribute("data-theme");
    try {
      localStorage.setItem("sp-theme", nextIsLight ? "light" : "dark");
    } catch {}
  };

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!document.startViewTransition || reduceMotion) {
    apply();
    return;
  }

  let x = window.innerWidth - 40;
  let y = 36;
  if (originEl) {
    const rect = originEl.getBoundingClientRect();
    x = rect.left + rect.width / 2;
    y = rect.top + rect.height / 2;
  }
  const endRadius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y)
  );
  const transition = document.startViewTransition(apply);
  transition.ready.then(() => {
    document.documentElement.animate(
      { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${endRadius}px at ${x}px ${y}px)`] },
      { duration: 480, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)", pseudoElement: "::view-transition-new(root)" }
    );
  }).catch(() => {});
}

/* ============================================================================
   Session Activity Feed (Live Delta Tracker)
   ============================================================================ */
function renderActivity() {
  const list = byId("activity-log");
  if (!list) return;
  if (!activityEntries.length) {
    list.innerHTML = '<li class="activity-empty">Menunggu pemicuan sensor IR masuk atau keluar…</li>';
    return;
  }
  list.replaceChildren(...activityEntries.map((entry) => {
    const li = document.createElement("li");
    li.className = "activity-item";
    const left = document.createElement("div");
    left.className = "activity-left";
    const badge = document.createElement("span");
    badge.className = `activity-badge ${entry.kind}`;
    badge.textContent = entry.badge;
    const msg = document.createElement("span");
    msg.className = "activity-msg";
    msg.textContent = entry.text;
    left.append(badge, msg);
    const ts = document.createElement("span");
    ts.className = "activity-time";
    ts.textContent = `${entry.time} WIB`;
    li.append(left, ts);
    return li;
  }));
}

function recordDelta(data) {
  if (!prevSnapshot) {
    prevSnapshot = {
      available: data.available,
      gate: data.gate,
      seq: data.last_event_seq,
    };
    return;
  }
  const nowLabel = shortTimeFmt.format(new Date());
  let changed = false;

  if (data.available !== null && prevSnapshot.available !== null && data.available !== prevSnapshot.available) {
    const entering = data.available < prevSnapshot.available;
    activityEntries.unshift({
      kind: entering ? "in" : "out",
      badge: entering ? "MASUK" : "KELUAR",
      text: `Slot kosong ${prevSnapshot.available} → ${data.available} (Event #${data.last_event_seq ?? "–"})`,
      time: nowLabel,
    });
    changed = true;
  } else if (data.gate && prevSnapshot.gate && data.gate !== prevSnapshot.gate) {
    activityEntries.unshift({
      kind: "gate",
      badge: data.gate === "Open" ? "BUKA" : "TUTUP",
      text: `Status gerbang berubah menjadi ${data.gate === "Open" ? "Buka" : "Tutup"}`,
      time: nowLabel,
    });
    changed = true;
  }

  if (changed) {
    activityEntries = activityEntries.slice(0, 18);
    renderActivity();
  }
  prevSnapshot = {
    available: data.available,
    gate: data.gate,
    seq: data.last_event_seq,
  };
}

/* ============================================================================
   Render Probabilities (CamHub Progress Bars)
   ============================================================================ */
function buildProbabilityNodes(probabilities, asListItem) {
  const supported = Object.entries(labels).filter(([code]) => code in probabilities);
  return supported.map(([code, label]) => {
    const score = Number(probabilities[code]) || 0;
    const pct = Math.round(score * 100);
    const el = document.createElement(asListItem ? "li" : "div");
    el.className = "prob-item";
    const row = document.createElement("div");
    row.className = "prob-row";
    const nameEl = document.createElement("span");
    nameEl.textContent = label;
    const valEl = document.createElement("span");
    valEl.textContent = percentFmt.format(score);
    row.append(nameEl, valEl);
    const bar = document.createElement("div");
    bar.className = `bar ${barTone[code] || ""}`;
    const fill = document.createElement("i");
    fill.style.setProperty("--w", `${pct}%`);
    bar.append(fill);
    el.append(row, bar);
    return el;
  });
}

/* ============================================================================
   Main State Render
   ============================================================================ */
function display(data, rttMs) {
  const state = data.device.state;
  const isWarn = state === "stale" || state === "out_of_sync";
  const chip = byId("conn-chip");
  if (chip) {
    chip.classList.remove("ok", "warn", "bad");
    chip.classList.add(isWarn ? "warn" : "ok");
  }
  write("connection", state === "online" ? "Server online" : "Server online (cek gerbang)");
  write("poll-rtt", Number.isFinite(rttMs) ? `${Math.round(rttMs)} ms` : "");

  write("device", deviceLabels[state] ?? "Status tidak dikenal");
  byId("device")?.classList.toggle("warning", isWarn);

  write("device-id", data.device.id ?? "gate-01");
  write("hw-device-id", data.device.id ?? "gate-01");
  write("event-seq", `#${data.last_event_seq ?? "–"}`);
  write("hw-seq", `#${data.last_event_seq ?? "–"}`);
  write("hw-sync-state", state === "online" ? "Sinkron" : state);

  for (const key of ["available", "occupied", "capacity"]) {
    write(key, String(data[key] ?? "–"));
  }
  const gateText = { Open: "Buka", Closed: "Tutup" }[data.gate] ?? "–";
  write("gate", gateText);
  for (const [direction, prefix] of [["masuk", "gate-in"], ["keluar", "gate-out"]]) {
    const events = data.gate_events?.[direction];
    showGateStatus(prefix, events?.status);
    write(`${prefix}-total`, String(events?.total ?? 0));
    write(`${prefix}-last`, events?.last_received_at
      ? `Terakhir ${timeFmt.format(new Date(events.last_received_at))} WIB · Event #${events.last_event_seq}`
      : `Belum ada event ${direction}`);
  }
  write("tab-badge-avail", data.available !== null ? `${data.available}/${data.capacity}` : "–");

  // KPI Dynamic Color Tones
  const kpiAvail = byId("kpi-available");
  const kpiOcc = byId("kpi-occupied");
  const kpiGate = byId("kpi-gate");
  if (kpiAvail) {
    kpiAvail.classList.remove("good", "warn", "bad");
    if (data.available === 0) kpiAvail.classList.add("bad");
    else if (data.available !== null && data.capacity > 1 && data.available <= 1) kpiAvail.classList.add("warn");
    else kpiAvail.classList.add("good");
  }
  write(
    "kpi-available-sub",
    data.available === null
      ? "Menunggu data gerbang"
      : data.available === 0
      ? "Parkir penuh — akses masuk ditahan"
      : "Tersedia untuk kendaraan masuk"
  );

  const ratio = data.capacity && data.occupied !== null ? data.occupied / data.capacity : 0;
  const pct = Math.round(ratio * 100);
  if (kpiOcc) {
    kpiOcc.classList.remove("good", "warn", "bad");
    if (pct >= 100) kpiOcc.classList.add("bad");
    else if (pct >= 75) kpiOcc.classList.add("warn");
  }
  write("kpi-occupied-sub", data.occupied !== null ? `${pct}% dari kapasitas total` : "Okupansi saat ini");
  write("occupancy-pct", `${pct}% terisi`);
  write("occupancy-ratio", data.occupied !== null ? `${data.occupied} / ${data.capacity} slot` : "– / –");

  const barWrap = byId("occupancy-bar-wrap");
  const barFill = byId("occupancy-bar");
  if (barWrap && barFill) {
    barWrap.classList.remove("ok", "warn", "bad");
    barWrap.classList.add(pct >= 100 ? "bad" : pct >= 75 ? "warn" : "ok");
    barFill.style.setProperty("--w", `${pct}%`);
  }

  // Gate & Physical LED Inference (matches SmartParking.ino formula)
  const ledRed = state !== "online" || data.available === 0 || data.gate === "Open";
  if (kpiGate) {
    kpiGate.classList.remove("info", "warn");
    if (data.gate === "Open") kpiGate.classList.add("info");
  }
  write("kpi-gate-sub", data.gate === "Open" ? "Siklus gerbang aktif" : "Gerbang siaga tertutup");

  const ledPreview = byId("led-preview");
  if (ledPreview) {
    ledPreview.classList.toggle("is-red", ledRed);
    ledPreview.classList.toggle("is-green", !ledRed);
  }
  write("led-label", ledRed ? "LED: Merah (Sibuk/Penuh)" : "LED: Hijau (Siap)");
  write("hw-led-state", ledRed ? "Merah ON" : "Hijau ON");

  // Virtual LCD 16x2 Mirror
  const lcdL1 = data.available !== null ? `Sisa Slot: ${data.available}/${data.capacity}` : "Sisa Slot: -/-";
  const lcdL2 =
    data.gate === "Open"
      ? "Status: BUKA"
      : state === "out_of_sync"
      ? "Gangguan jurnal"
      : state !== "online"
      ? "Menunggu server"
      : data.available === 0
      ? "Parkir Penuh!"
      : "Status: TUTUP";
  write("lcd-line-1", lcdL1);
  write("lcd-line-2", lcdL2);

  // Parking Bays Visual Grid
  const key = `${data.capacity}/${data.occupied}`;
  if (slotsKey !== key) {
    const items = [];
    for (let i = 0; data.occupied !== null && i < data.capacity; i++) {
      const isOccupied = i < data.occupied;
      const item = document.createElement("li");
      item.className = isOccupied ? "occupied" : "free";
      const top = document.createElement("div");
      top.className = "slot-top";
      const code = document.createElement("span");
      code.textContent = `SLOT ${String(i + 1).padStart(2, "0")}`;
      const dot = document.createElement("span");
      dot.className = "slot-dot";
      top.append(code, dot);
      const label = document.createElement("span");
      label.className = "slot-state";
      label.textContent = isOccupied ? "Terisi" : "Kosong";
      item.append(top, label);
      items.push(item);
    }
    byId("slots")?.replaceChildren(...items);
    slotsKey = key;
  }

  write(
    "last-seen",
    data.device.last_seen_at
      ? `Kontak terakhir ${timeFmt.format(new Date(data.device.last_seen_at))} WIB`
      : ""
  );

  // Prediction Section (Overview + ML Tab)
  const prediction = data.prediction;
  write("horizon", String(prediction.horizon_minutes));
  write("ml-horizon-val", `${prediction.horizon_minutes} mnt`);
  write("ml-window-val", `${prediction.feature_window_minutes} mnt`);
  write("ml-mode-val", prediction.demo ? "Demo cepat" : "Normal");

  const ready = prediction.state === "ready";
  const predText = ready
    ? labels[prediction.category]
    : prediction.reason === "warming_up"
    ? `Menunggu riwayat gerbang (${prediction.feature_window_minutes} menit)`
    : "Prediksi belum tersedia.";

  write("prediction", predText);
  write("ml-category-mirror", predText);
  write("ml-state-tag", ready ? "Siap" : prediction.reason === "warming_up" ? "Warming up" : "Belum siap");

  const sourceText = prediction.demo
    ? "Model Random Forest dari data simulasi (mode demo tanpa waktu tunggu)."
    : "Model Random Forest dari data simulasi.";
  const srcNode = byId("prediction-source");
  if (srcNode) srcNode.hidden = !ready || prediction.source !== "simulasi";
  write("prediction-source", sourceText);
  write("ml-source-mirror", ready ? sourceText : "Model aktif tetapi masih mengumpulkan riwayat gerbang.");

  const probEl = byId("probabilities");
  const timeEl = byId("prediction-time");
  if (probEl) probEl.hidden = !ready;
  if (timeEl) timeEl.hidden = !ready;

  if (ready && prediction.probabilities) {
    const classNames = Object.keys(prediction.probabilities).map((k) => labels[k] ?? k);
    write("ml-classes-val", classNames.join(" / "));
    probEl?.replaceChildren(...buildProbabilityNodes(prediction.probabilities, true));
    byId("ml-bars")?.replaceChildren(...buildProbabilityNodes(prediction.probabilities, false));

    const updated = timeFmt.format(new Date(prediction.updated_at));
    const target = timeFmt.format(new Date(prediction.target_at));
    const timeCopy = `Diperbarui ${updated} WIB · Perkiraan untuk ${target} WIB.`;
    write("prediction-time", timeCopy);
    write("ml-time-mirror", timeCopy);
  } else {
    write("ml-classes-val", data.capacity === 1 ? "Tersedia / Penuh" : "3 kelas");
    byId("ml-bars")?.replaceChildren();
    write("ml-time-mirror", "");
  }

  recordDelta(data);
  movePill();
}

function displayOffline() {
  showGateStatus("gate-in");
  showGateStatus("gate-out");
  const chip = byId("conn-chip");
  if (chip) {
    chip.classList.remove("ok", "warn");
    chip.classList.add("bad");
  }
  write("connection", "Koneksi ke Server Terputus");
  write("poll-rtt", "");
  write(
    "device",
    slotsKey && byId("slots")?.childElementCount
      ? "Status parkir belum bisa diperbarui. Angka menunjukkan catatan terakhir."
      : "Status parkir belum bisa dimuat."
  );
  byId("device")?.classList.add("warning");
  write("prediction", "Prediksi belum tersedia.");
  write("ml-category-mirror", "Prediksi belum tersedia.");
  if (byId("prediction-source")) byId("prediction-source").hidden = true;
  if (byId("probabilities")) byId("probabilities").hidden = true;
  if (byId("prediction-time")) byId("prediction-time").hidden = true;
}

/* ============================================================================
   Fast Polling Loop (150 ms)
   ============================================================================ */
async function poll() {
  clearTimeout(pollTimer);
  const configured = Number(document.body.dataset.poll) * 1000;
  const interval = Math.max(100, Math.min(150, Number.isFinite(configured) && configured > 0 ? configured : 150));
  const started = performance.now();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), Math.max(2000, interval));
  try {
    const response = await fetch("/status", { signal: controller.signal, cache: "no-store" });
    if (!response.ok) throw new Error("Status tidak tersedia");
    const payload = await response.json();
    display(payload, performance.now() - started);
  } catch {
    displayOffline();
  } finally {
    clearTimeout(timeout);
    pollTimer = setTimeout(poll, Math.max(0, interval - (performance.now() - started)));
  }
}

/* ============================================================================
   Event Wiring & Keyboard Shortcuts (CamHub Style: 1/2/3, R, T)
   ============================================================================ */
document.addEventListener("click", (ev) => {
  const goBtn = ev.target.closest("[data-go]");
  if (goBtn) {
    goTab(goBtn.dataset.go);
    return;
  }
  const actBtn = ev.target.closest("[data-act]");
  if (!actBtn) return;
  const act = actBtn.dataset.act;
  if (act === "theme") {
    toggleTheme(actBtn);
  } else if (act === "refresh") {
    actBtn.classList.remove("spinning");
    void actBtn.offsetWidth;
    actBtn.classList.add("spinning");
    poll();
  }
});

byId("btn-clear-log")?.addEventListener("click", () => {
  activityEntries = [];
  renderActivity();
});

window.addEventListener("resize", movePill);

document.addEventListener("keydown", (ev) => {
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
  if (ev.key === "1") goTab(0);
  else if (ev.key === "2") goTab(1);
  else if (ev.key === "3") goTab(2);
  else if (ev.key === "t" || ev.key === "T") toggleTheme(byId("btn-theme"));
  else if (ev.key === "r" || ev.key === "R") poll();
});

goTab(0);
poll();
