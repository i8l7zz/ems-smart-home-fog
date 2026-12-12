/* FogEMS Interactive Console Controller */

const state = {
  playing: false,
  timerId: null,
  speed: 1,
  mode: "fog",
  internetOnline: true,
  houseId: "house_1",
  thresholdW: 3000,
  lastPayload: null,
  benchmarkLoaded: false,
};

let liveChart = null;
let benchHourlyChart = null;
let benchMetricsChart = null;

const $ = (id) => document.getElementById(id);

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function apiPost(url, body = {}) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function initCharts() {
  if (typeof Chart === "undefined") return;

  Chart.defaults.font.family = "'IBM Plex Sans', sans-serif";
  Chart.defaults.color = "#4a5753";

  const liveCtx = $("livePowerChart").getContext("2d");
  liveChart = new Chart(liveCtx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "REFIT Baseline (W)",
          data: [],
          borderColor: "#64748b",
          borderDash: [5, 4],
          borderWidth: 1.75,
          pointRadius: 0,
          tension: 0.15,
        },
        {
          label: "Managed Load (W)",
          data: [],
          borderColor: "#0d6e52",
          backgroundColor: "rgba(13, 110, 82, 0.08)",
          fill: true,
          borderWidth: 2.25,
          pointRadius: 0,
          tension: 0.15,
        },
        {
          label: "Peak Limit (W)",
          data: [],
          borderColor: "#b91c1c",
          borderDash: [2, 3],
          borderWidth: 1.25,
          pointRadius: 0,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: "#141a18",
          titleFont: { family: "'IBM Plex Mono', monospace", size: 12 },
          bodyFont: { family: "'IBM Plex Mono', monospace", size: 12 },
        },
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: { maxTicksLimit: 10, font: { family: "'IBM Plex Mono', monospace", size: 11 } },
        },
        y: {
          beginAtZero: true,
          suggestedMax: 5000,
          grid: { color: "#e8ecea" },
          ticks: {
            font: { family: "'IBM Plex Mono', monospace", size: 11 },
            callback: (v) => `${v} W`,
          },
        },
      },
    },
  });
}

function updateOutageBanner() {
  const banner = $("outageBanner");
  const text = $("outageBannerText");
  const btn = $("outageBtn");
  const lbl = $("outageLabel");

  if (state.internetOnline) {
    banner.hidden = true;
    btn.classList.remove("is-offline");
    btn.setAttribute("aria-pressed", "false");
    lbl.textContent = "Internet Online";
  } else {
    banner.hidden = false;
    btn.classList.add("is-offline");
    btn.setAttribute("aria-pressed", "true");
    lbl.textContent = "Internet Offline";
    if (state.mode === "fog") {
      banner.classList.add("is-fog-safe");
      text.textContent = "WAN Internet Offline — Fog Node remains 100% operational locally and buffers summaries for later sync.";
    } else {
      banner.classList.remove("is-fog-safe");
      text.textContent = "WAN Internet Offline — Cloud-Only EMS is UNREACHABLE. Overload protection is suspended!";
    }
  }
}

function appendLogEntries(payload) {
  if (!payload.actions || payload.actions.length === 0) return;
  const logEl = $("eventLog");
  const empty = logEl.querySelector(".log-empty");
  if (empty) empty.remove();

  const timeStr = (payload.timestamp || "").slice(11, 16);
  payload.actions.forEach((msg) => {
    const row = document.createElement("div");
    row.className = "log-entry";
    const isAlert = msg.includes("UNREACHABLE") || msg.includes("OVERLOAD");
    row.innerHTML = `
      <span class="log-time">${timeStr}</span>
      <span class="log-mode ${payload.mode}">${payload.mode}</span>
      <span class="log-msg ${isAlert ? "is-alert" : ""}">${msg}</span>
    `;
    logEl.prepend(row);
  });

  while (logEl.children.length > 40) {
    logEl.removeChild(logEl.lastChild);
  }
}

function renderLivePayload(data) {
  state.lastPayload = data;

  // Dataset badge
  const badge = $("datasetBadge");
  badge.textContent = data.is_real_refit ? `REFIT Real (${data.dataset_file})` : `REFIT Schema Sample`;
  badge.classList.toggle("is-real", Boolean(data.is_real_refit));

  // Telemetry readout strip
  const managedEl = $("valManagedW");
  managedEl.textContent = Math.round(data.managed_total_w).toLocaleString();
  managedEl.className = "meter-value" + (data.managed_total_w > data.threshold_w ? " accent-danger" : "");
  $("valBaselineDiff").textContent = `Baseline ${Math.round(data.baseline_total_w).toLocaleString()} W`;

  const latEl = $("valLatencyMs");
  if (!data.ems_active) {
    latEl.textContent = "TIMEOUT";
    latEl.className = "meter-value accent-danger";
    $("valModeNote").textContent = "Cloud unreachable";
  } else {
    latEl.textContent = data.latency_ms.toFixed(1);
    latEl.className = "meter-value" + (data.mode === "fog" ? " accent-ok" : "");
    $("valModeNote").textContent = data.mode === "fog" ? "Local LAN" : "Remote WAN";
  }

  $("valWanKb").textContent = data.cumulative_wan_kb.toFixed(2);
  $("valPrivacyNote").textContent = data.mode === "fog" ? "Aggregated Only" : "Raw Exposed";

  $("valSimClock").textContent = (data.timestamp || "").slice(11, 16);
  const tariffEl = $("valTariffBadge");
  tariffEl.textContent = data.tariff_period.replace("_", " ");
  tariffEl.className = "tariff-tag" + (data.tariff_period === "peak" ? " is-peak" : "");
  $("valTariffRate").textContent = `${data.tariff_rate_sar.toFixed(2)} SAR/kWh`;

  const emsEl = $("valEmsState");
  if (!data.ems_active) {
    emsEl.textContent = "SUSPENDED";
    emsEl.className = "state-pill state-danger";
  } else if (data.saved_w > 10) {
    emsEl.textContent = `SAVING ${Math.round(data.saved_w)} W`;
    emsEl.className = "state-pill state-warn";
  } else {
    emsEl.textContent = "PROTECTED";
    emsEl.className = "state-pill state-ok";
  }
  $("valSavedKwh").textContent = `Saved ${data.cumulative_saved_kwh.toFixed(3)} kWh`;

  // Update live chart
  if (liveChart && Array.isArray(data.history)) {
    liveChart.data.labels = data.history.map((h) => h.timestamp);
    liveChart.data.datasets[0].data = data.history.map((h) => h.baseline_w);
    liveChart.data.datasets[1].data = data.history.map((h) => h.managed_w);
    liveChart.data.datasets[1].borderColor = data.mode === "fog" ? "#0d6e52" : "#2b547e";
    liveChart.data.datasets[1].backgroundColor =
      data.mode === "fog" ? "rgba(13, 110, 82, 0.08)" : "rgba(43, 84, 126, 0.08)";
    liveChart.data.datasets[2].data = data.history.map(() => data.threshold_w);
    liveChart.update("none");
  }

  // Appliance table
  const tbody = $("applianceTableBody");
  const sumBaseApps = data.appliances.reduce((acc, a) => acc + a.baseline_w, 0);
  const bgLoadW = Math.max(0, Math.round(data.baseline_total_w - sumBaseApps));

  const appRowsHtml = data.appliances
    .map((app) => {
      const stateClass =
        app.status === "SHED" || app.status === "MANUAL_OFF"
          ? "state-danger"
          : app.status === "DEFERRED" || app.status === "ECO"
            ? "state-warn"
            : app.status === "ON"
              ? "state-ok"
              : "state-muted";
      const isCut = app.status === "MANUAL_OFF";
      const controlHtml =
        app.priority === "critical"
          ? `<span class="protected-lbl">LOCKED</span>`
          : `<button class="cut-btn ${isCut ? "is-cut" : ""}" data-col="${app.column}" data-cut="${isCut}" type="button">${isCut ? "Restore" : "Cut"}</button>`;

      return `
        <tr>
          <td><strong>${app.name}</strong></td>
          <td><span class="prio-tag prio-${app.priority}">${app.priority}</span></td>
          <td class="num">${Math.round(app.baseline_w)} W</td>
          <td class="num">${Math.round(app.managed_w)} W</td>
          <td><span class="state-pill ${stateClass}">${app.status}</span></td>
          <td class="num">${controlHtml}</td>
        </tr>
      `;
    })
    .join("");

  tbody.innerHTML =
    appRowsHtml +
    `<tr class="bg-load-row">
      <td><em>Other Unmonitored Circuits</em></td>
      <td><span class="prio-tag prio-critical">base</span></td>
      <td class="num">${bgLoadW} W</td>
      <td class="num">${bgLoadW} W</td>
      <td><span class="state-pill state-muted">FIXED</span></td>
      <td class="num"><span class="protected-lbl">N/A</span></td>
    </tr>`;

  appendLogEntries(data);
}

async function stepLive(ticks = 1) {
  try {
    const data = await apiGet(`/api/live/step?ticks=${ticks}`);
    renderLivePayload(data);
  } catch (err) {
    console.error("Live step failed:", err);
  }
}

function setPlaying(shouldPlay) {
  state.playing = shouldPlay;
  $("playPauseLabel").textContent = shouldPlay ? "Pause" : "Play";
  if (state.timerId) {
    clearInterval(state.timerId);
    state.timerId = null;
  }
  if (shouldPlay) {
    state.timerId = setInterval(() => {
      if (!document.hidden) stepLive(state.speed);
    }, 900);
  }
}

async function runBenchmarkView() {
  const btn = $("runBenchmarkBtn");
  btn.disabled = true;
  btn.textContent = "Running...";
  try {
    const [outStart, outEnd] = $("benchOutageSelect").value.split("-").map(Number);
    const res = await apiPost("/api/benchmark/run", {
      house_id: state.houseId,
      upper_threshold_w: state.thresholdW,
      lower_threshold_w: state.thresholdW - 500,
      outage_start_hour: outStart,
      outage_end_hour: outEnd,
      tou_defer_peak_deferrables: true,
    });
    renderBenchmark(res);
    state.benchmarkLoaded = true;
  } catch (err) {
    console.error("Benchmark failed:", err);
  } finally {
    btn.disabled = false;
    btn.textContent = "Run 24h Benchmark";
  }
}

function renderBenchmark(res) {
  $("bmLatPct").textContent = res.comparison.latency_reduction_pct.toFixed(1);
  $("bmLatDetail").textContent = `${res.fog.avg_latency_ms} vs ${res.cloud.avg_latency_ms} ms`;

  $("bmBwPct").textContent = res.comparison.bandwidth_savings_pct.toFixed(1);
  $("bmBwDetail").textContent = `${res.fog.wan_bandwidth_kb} vs ${res.cloud.wan_bandwidth_kb} KB`;

  $("bmOffFog").textContent = res.fog.offline_availability_pct.toFixed(0);
  $("bmOffCloud").textContent = `Cloud: ${res.cloud.offline_availability_pct.toFixed(0)}%`;

  $("bmPeakPct").textContent = res.comparison.peak_reduction_fog_pct.toFixed(1);
  $("bmPeakDetail").textContent = `${res.fog.peak_load_w} W vs ${res.baseline.peak_load_w} W`;

  $("bmCostPct").textContent = res.comparison.cost_savings_fog_pct.toFixed(1);
  $("bmCostDetail").textContent = `${res.fog.total_cost_sar} vs ${res.baseline.total_cost_sar} SAR`;

  $("benchMetaSub").textContent = `House: ${res.house_id.toUpperCase()} · Dataset: ${res.dataset_file} · Peak Limit: ${res.threshold_w} W · Outage: ${res.outage_window}`;

  const rows = [
    ["Average Response Latency (ms)", "—", `${res.fog.avg_latency_ms} ms`, `${res.cloud.avg_latency_ms} ms`, `${res.comparison.latency_reduction_pct}% faster`],
    ["95th Percentile Latency (ms)", "—", `${res.fog.p95_latency_ms} ms`, `${res.cloud.p95_latency_ms} ms`, "Predictable LAN RTT"],
    ["WAN Bandwidth Sent (KB / 24h)", "—", `${res.fog.wan_bandwidth_kb} KB`, `${res.cloud.wan_bandwidth_kb} KB`, `${res.comparison.bandwidth_savings_pct}% saved`],
    ["Offline Availability (Outage)", "—", `${res.fog.offline_availability_pct}%`, `${res.cloud.offline_availability_pct}%`, "Zero single point of failure"],
    ["Peak Load Recorded (W)", `${res.baseline.peak_load_w} W`, `${res.fog.peak_load_w} W`, `${res.cloud.peak_load_w} W`, `${res.comparison.peak_reduction_fog_pct}% peak shaved`],
    ["Overload Minutes (> Limit)", `${res.baseline.overload_minutes} min`, `${res.fog.overload_minutes} min`, `${res.cloud.overload_minutes} min`, "Sustained protection"],
    ["Total Energy Consumed (kWh)", `${res.baseline.total_kwh} kWh`, `${res.fog.total_kwh} kWh`, `${res.cloud.total_kwh} kWh`, "ToU + Load Shedding"],
    ["Daily Electricity Cost (SAR)", `${res.baseline.total_cost_sar} SAR`, `${res.fog.total_cost_sar} SAR`, `${res.cloud.total_cost_sar} SAR`, `${res.comparison.cost_savings_fog_pct}% cost saved`],
    ["Raw Appliance Data to Cloud", "—", "Protected (Local)", "Exposed (Raw Stream)", "Local privacy preservation"],
  ];

  $("benchTableBody").innerHTML = rows
    .map(
      ([metric, base, fog, cloud, adv]) => `
        <tr>
          <td><strong>${metric}</strong></td>
          <td class="num">${base}</td>
          <td class="num"><strong>${fog}</strong></td>
          <td class="num">${cloud}</td>
          <td><span class="state-pill state-ok">${adv}</span></td>
        </tr>
      `
    )
    .join("");

  if (typeof Chart === "undefined") return;

  // Hourly Chart
  const hourlyCtx = $("benchHourlyChart").getContext("2d");
  if (benchHourlyChart) benchHourlyChart.destroy();
  benchHourlyChart = new Chart(hourlyCtx, {
    type: "line",
    data: {
      labels: res.hourly_chart.map((h) => h.hour),
      datasets: [
        {
          label: "Baseline Max (W)",
          data: res.hourly_chart.map((h) => h.baseline_max_w),
          borderColor: "#64748b",
          borderDash: [5, 4],
          borderWidth: 1.75,
          pointRadius: 0,
        },
        {
          label: "Cloud-Only Max (W)",
          data: res.hourly_chart.map((h) => h.cloud_max_w),
          borderColor: "#2b547e",
          borderWidth: 2,
          pointRadius: 0,
        },
        {
          label: "Fog Node Max (W)",
          data: res.hourly_chart.map((h) => h.fog_max_w),
          borderColor: "#0d6e52",
          backgroundColor: "rgba(13, 110, 82, 0.08)",
          fill: true,
          borderWidth: 2.5,
          pointRadius: 0,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { grid: { display: false }, ticks: { font: { family: "'IBM Plex Mono', monospace", size: 11 } } },
        y: { beginAtZero: true, grid: { color: "#e8ecea" }, ticks: { callback: (v) => `${v} W` } },
      },
    },
  });

  // Bar Metrics Chart
  const metricsCtx = $("benchMetricsChart").getContext("2d");
  if (benchMetricsChart) benchMetricsChart.destroy();
  benchMetricsChart = new Chart(metricsCtx, {
    type: "bar",
    data: {
      labels: ["Avg Latency (ms)", "WAN Traffic (KB)", "Overload Mins"],
      datasets: [
        {
          label: "Fog Node",
          data: [res.fog.avg_latency_ms, res.fog.wan_bandwidth_kb, res.fog.overload_minutes],
          backgroundColor: "#0d6e52",
          borderRadius: 3,
        },
        {
          label: "Cloud-Only",
          data: [res.cloud.avg_latency_ms, res.cloud.wan_bandwidth_kb, res.cloud.overload_minutes],
          backgroundColor: "#2b547e",
          borderRadius: 3,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: { grid: { display: false } },
        y: { beginAtZero: true, grid: { color: "#e8ecea" } },
      },
    },
  });
}

function bindEvents() {
  // Tabs
  $("tabLive").addEventListener("click", () => {
    $("viewLive").hidden = false;
    $("viewBenchmark").hidden = true;
    $("tabLive").classList.add("is-active");
    $("tabLive").setAttribute("aria-pressed", "true");
    $("tabBenchmark").classList.remove("is-active");
    $("tabBenchmark").setAttribute("aria-pressed", "false");
  });

  $("tabBenchmark").addEventListener("click", () => {
    setPlaying(false);
    $("viewLive").hidden = true;
    $("viewBenchmark").hidden = false;
    $("tabBenchmark").classList.add("is-active");
    $("tabBenchmark").setAttribute("aria-pressed", "true");
    $("tabLive").classList.remove("is-active");
    $("tabLive").setAttribute("aria-pressed", "false");
    if (!state.benchmarkLoaded) runBenchmarkView();
  });

  // Mode toggle
  $("modeFogBtn").addEventListener("click", async () => {
    state.mode = "fog";
    $("modeFogBtn").classList.add("is-active");
    $("modeFogBtn").setAttribute("aria-pressed", "true");
    $("modeCloudBtn").classList.remove("is-active");
    $("modeCloudBtn").setAttribute("aria-pressed", "false");
    await apiPost("/api/live/control", { mode: "fog" });
    updateOutageBanner();
    stepLive(1);
  });

  $("modeCloudBtn").addEventListener("click", async () => {
    state.mode = "cloud";
    $("modeCloudBtn").classList.add("is-active");
    $("modeCloudBtn").setAttribute("aria-pressed", "true");
    $("modeFogBtn").classList.remove("is-active");
    $("modeFogBtn").setAttribute("aria-pressed", "false");
    await apiPost("/api/live/control", { mode: "cloud" });
    updateOutageBanner();
    stepLive(1);
  });

  // Internet Outage Toggle
  $("outageBtn").addEventListener("click", async () => {
    state.internetOnline = !state.internetOnline;
    await apiPost("/api/live/control", { internet_online: state.internetOnline });
    updateOutageBanner();
    stepLive(1);
  });

  // House Switcher
  $("houseSelect").addEventListener("change", async (e) => {
    state.houseId = e.target.value;
    await apiPost("/api/live/control", { house_id: state.houseId });
    state.benchmarkLoaded = false;
    if (!$("viewBenchmark").hidden) {
      runBenchmarkView();
    } else {
      stepLive(1);
    }
  });

  // Replay Controls
  $("playPauseBtn").addEventListener("click", () => setPlaying(!state.playing));
  $("stepBtn").addEventListener("click", () => stepLive(1));

  document.querySelectorAll(".speed-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.speed = Number(btn.dataset.speed);
      document.querySelectorAll(".speed-btn").forEach((b) => b.classList.remove("is-active"));
      btn.classList.add("is-active");
    });
  });

  document.querySelectorAll(".jump-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const data = await apiPost(`/api/live/jump?target=${btn.dataset.jump}`);
      renderLivePayload(data);
    });
  });

  // Threshold Slider
  $("thresholdSlider").addEventListener("input", (e) => {
    const val = Number(e.target.value);
    $("thresholdVal").textContent = `${val} W`;
    $("lblUpperThresh").textContent = val;
    $("lblLowerThresh").textContent = val - 500;
  });

  $("thresholdSlider").addEventListener("change", async (e) => {
    state.thresholdW = Number(e.target.value);
    await apiPost("/api/live/control", {
      upper_threshold_w: state.thresholdW,
      lower_threshold_w: state.thresholdW - 500,
    });
    state.benchmarkLoaded = false;
    stepLive(1);
  });

  // Appliance Manual Cut/Restore
  $("applianceTableBody").addEventListener("click", async (e) => {
    const btn = e.target.closest(".cut-btn");
    if (!btn) return;
    const column = btn.dataset.col;
    const currentlyCut = btn.dataset.cut === "true";
    await apiPost("/api/live/override", { column, turn_off: !currentlyCut });
    stepLive(1);
  });

  // Clear Log
  $("clearLogBtn").addEventListener("click", () => {
    $("eventLog").innerHTML = `<div class="log-empty">Log cleared.</div>`;
  });

  // Benchmark buttons
  $("runBenchmarkBtn").addEventListener("click", runBenchmarkView);
  $("exportCsvBtn").addEventListener("click", () => {
    const [outStart, outEnd] = $("benchOutageSelect").value.split("-").map(Number);
    const url = `/api/benchmark/export.csv?house_id=${state.houseId}&upper_threshold_w=${state.thresholdW}&outage_start_hour=${outStart}&outage_end_hour=${outEnd}`;
    window.location.href = url;
  });
}

window.addEventListener("DOMContentLoaded", async () => {
  initCharts();
  bindEvents();
  updateOutageBanner();
  // Warm up with 12 initial ticks so the chart immediately displays a meaningful trend
  await stepLive(12);
});
