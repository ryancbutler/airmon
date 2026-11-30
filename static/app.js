(() => {
  const state = {
    unit: "F",
    range: "all",
    latest: null,
    readings: [],
    stats: { count: 0 },
    measureStatus: { in_progress: false },
    pollTimer: null,
    statusTimer: null,
    bannerTimer: null,
  };

  const els = {
    deviceMeta: document.getElementById("device-meta"),
    unitF: document.getElementById("unit-f"),
    unitC: document.getElementById("unit-c"),
    measureBtn: document.getElementById("measure-btn"),
    measureLabel: document.getElementById("measure-label"),
    banner: document.getElementById("status-banner"),
    cardAqi: document.getElementById("card-aqi"),
    aqiBadge: document.getElementById("aqi-badge"),
    aqiLabel: document.getElementById("aqi-label"),
    aqiDetail: document.getElementById("aqi-detail"),
    lastUpdated: document.getElementById("last-updated"),
    cardBattery: document.getElementById("card-battery"),
    batteryBadge: document.getElementById("battery-badge"),
    valBattery: document.getElementById("val-battery"),
    batteryMeter: document.getElementById("battery-meter"),
    batteryFill: document.getElementById("battery-fill"),
    subBattery: document.getElementById("sub-battery"),
    tempUnitTag: document.getElementById("temp-unit-tag"),
    valTemp: document.getElementById("val-temp"),
    subTemp: document.getElementById("sub-temp"),
    valHumidity: document.getElementById("val-humidity"),
    subHumidity: document.getElementById("sub-humidity"),
    valPm25: document.getElementById("val-pm25"),
    subPm25: document.getElementById("sub-pm25"),
    valPm10: document.getElementById("val-pm10"),
    subPm10: document.getElementById("sub-pm10"),
    readingCount: document.getElementById("reading-count"),
    exportLink: document.getElementById("export-link"),
    legendTemp: document.getElementById("legend-temp"),
    thTemp: document.getElementById("th-temp"),
    chartClimate: document.getElementById("chart-climate"),
    chartPm: document.getElementById("chart-pm"),
    readingsBody: document.getElementById("readings-body"),
    tooltip: document.getElementById("chart-tooltip"),
  };

  function cToF(c) {
    return Math.round((c * 9 / 5 + 32) * 10) / 10;
  }

  function formatTemp(reading) {
    if (!reading) return "—";
    const val = state.unit === "F"
      ? (reading.temperature_f ?? cToF(reading.temperature_c))
      : reading.temperature_c;
    return `${Number(val).toFixed(1)}°${state.unit}`;
  }

  function tempNumber(reading) {
    return state.unit === "F"
      ? Number(reading.temperature_f ?? cToF(reading.temperature_c))
      : Number(reading.temperature_c);
  }

  function classifyPm25(pm25) {
    if (pm25 == null) {
      return { level: "", badge: "—", label: "No Data", detail: 'Click "Measure Now" or run airmon.py to capture a reading.' };
    }
    if (pm25 <= 12) {
      return { level: "good", badge: "Good", label: "Clean Air", detail: "PM2.5 is within healthy EPA Good levels (≤ 12 µg/m³)." };
    }
    if (pm25 <= 35) {
      return { level: "moderate", badge: "Moderate", label: "Acceptable", detail: "PM2.5 is moderate (13–35 µg/m³); sensitive individuals may notice." };
    }
    if (pm25 <= 55) {
      return { level: "sensitive", badge: "Sensitive", label: "Elevated Particles", detail: "Unhealthy for sensitive groups (36–55 µg/m³). Consider ventilation." };
    }
    if (pm25 <= 150) {
      return { level: "unhealthy", badge: "Unhealthy", label: "Poor Air Quality", detail: "Unhealthy PM2.5 levels (56–150 µg/m³). Improve air filtration." };
    }
    return { level: "hazardous", badge: "Hazardous", label: "Very High Particulates", detail: "Very unhealthy or hazardous particulate concentration (> 150 µg/m³)." };
  }

  function classifyBattery(pct) {
    if (pct == null) {
      return { level: "", badge: "—" };
    }
    const val = Math.max(0, Math.min(100, Number(pct)));
    if (val >= 100) {
      return { level: "good", badge: "Full" };
    }
    if (val > 50) {
      return { level: "good", badge: "Good" };
    }
    if (val > 20) {
      return { level: "moderate", badge: "Medium" };
    }
    return { level: "unhealthy", badge: "Low" };
  }

  function formatDateTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString([], {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      second: "2-digit",
    });
  }

  function formatShortTime(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    if (state.range === "24h") {
      return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    }
    return d.toLocaleDateString([], { month: "short", day: "numeric" });
  }

  function relativeTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    const diffSec = Math.max(0, Math.round((Date.now() - d.getTime()) / 1000));
    if (diffSec < 15) return "just now";
    if (diffSec < 60) return `${diffSec}s ago`;
    const mins = Math.floor(diffSec / 60);
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ${mins % 60}m ago`;
    const days = Math.floor(hrs / 24);
    return `${days}d ago`;
  }

  function showBanner(msg, kind = "info", autoHideMs = 0) {
    clearTimeout(state.bannerTimer);
    if (!msg) {
      els.banner.classList.add("hidden");
      return;
    }
    els.banner.textContent = msg;
    els.banner.className = `status-banner ${kind}`;
    if (autoHideMs > 0) {
      state.bannerTimer = setTimeout(() => {
        els.banner.classList.add("hidden");
      }, autoHideMs);
    }
  }

  function renderUnitControls() {
    els.unitF.classList.toggle("active", state.unit === "F");
    els.unitC.classList.toggle("active", state.unit === "C");
    const unitText = `°${state.unit}`;
    els.tempUnitTag.textContent = unitText;
    els.legendTemp.textContent = `Temp (${unitText})`;
    els.thTemp.textContent = `Temp (${unitText})`;
  }

  function renderMeasureButton() {
    const busy = Boolean(state.measureStatus?.in_progress);
    els.measureBtn.disabled = busy;
    els.measureBtn.classList.toggle("busy", busy);
    if (busy) {
      let elapsed = "";
      if (state.measureStatus.started_at) {
        const secs = Math.max(0, Math.round((Date.now() - new Date(state.measureStatus.started_at).getTime()) / 1000));
        elapsed = ` (${secs}s)`;
      }
      els.measureLabel.textContent = `Measuring…${elapsed}`;
    } else {
      els.measureLabel.textContent = "Measure Now";
    }
  }

  function renderSummary() {
    const latest = state.latest;
    const stats = state.stats || { count: 0 };

    if (latest) {
      const parts = [];
      if (latest.device) parts.push(latest.device);
      if (latest.address) parts.push(latest.address);
      if (latest.hardware_version != null && latest.software_version != null) {
        parts.push(`HW v${latest.hardware_version} · SW v${latest.software_version}`);
      }
      els.deviceMeta.textContent = parts.join(" · ") || "AirMon connected";

      const aqi = classifyPm25(latest.pm2_5);
      els.cardAqi.dataset.level = aqi.level;
      els.aqiBadge.textContent = aqi.badge;
      els.aqiBadge.className = `pill ${aqi.level}`;
      els.aqiLabel.textContent = aqi.label;
      els.aqiDetail.textContent = aqi.detail;
      els.lastUpdated.textContent = `Updated ${relativeTime(latest.recorded_at)} (${formatDateTime(latest.recorded_at)})`;

      if (latest.battery_percent != null) {
        const pct = Math.max(0, Math.min(100, Number(latest.battery_percent)));
        const bat = classifyBattery(pct);
        els.cardBattery.dataset.level = bat.level;
        els.batteryBadge.textContent = bat.badge;
        els.batteryBadge.className = `pill ${bat.level}`;
        els.valBattery.textContent = `${pct}%`;
        els.batteryFill.style.width = `${pct}%`;
        els.batteryMeter.setAttribute("aria-valuenow", String(pct));
      } else {
        els.cardBattery.dataset.level = "";
        els.batteryBadge.textContent = "—";
        els.batteryBadge.className = "pill";
        els.valBattery.textContent = "—";
        els.batteryFill.style.width = "0%";
        els.batteryMeter.setAttribute("aria-valuenow", "0");
      }

      els.valTemp.textContent = formatTemp(latest);
      els.valHumidity.textContent = `${Number(latest.relative_humidity_percent).toFixed(1)}%`;
      els.valPm25.textContent = String(latest.pm2_5);
      els.valPm10.textContent = String(latest.pm10);
    } else {
      els.deviceMeta.textContent = "Waiting for first reading…";
      const aqi = classifyPm25(null);
      els.cardAqi.dataset.level = "";
      els.aqiBadge.textContent = "—";
      els.aqiBadge.className = "pill";
      els.aqiLabel.textContent = aqi.label;
      els.aqiDetail.textContent = aqi.detail;
      els.lastUpdated.textContent = "No readings yet";
      els.cardBattery.dataset.level = "";
      els.batteryBadge.textContent = "—";
      els.batteryBadge.className = "pill";
      els.valBattery.textContent = "—";
      els.batteryFill.style.width = "0%";
      els.batteryMeter.setAttribute("aria-valuenow", "0");
      els.valTemp.textContent = "—";
      els.valHumidity.textContent = "—";
      els.valPm25.textContent = "—";
      els.valPm10.textContent = "—";
    }

    if (stats.count > 0) {
      const t = state.unit === "F" ? stats.temperature_f : stats.temperature_c;
      const u = `°${state.unit}`;
      els.subTemp.textContent = `Min ${t.min}${u} · Avg ${t.avg}${u} · Max ${t.max}${u}`;
      const h = stats.relative_humidity_percent;
      els.subHumidity.textContent = `Min ${h.min}% · Avg ${h.avg}% · Max ${h.max}%`;
      const p25 = stats.pm2_5;
      els.subPm25.textContent = `Min ${p25.min} · Avg ${p25.avg} · Max ${p25.max}`;
      const p10 = stats.pm10;
      els.subPm10.textContent = `Min ${p10.min} · Avg ${p10.avg} · Max ${p10.max}`;
      if (stats.battery_percent) {
        const b = stats.battery_percent;
        els.subBattery.textContent = `Min ${b.min}% · Avg ${b.avg}% · Max ${b.max}%`;
      } else {
        els.subBattery.textContent = "Min — · Avg — · Max —";
      }
    } else {
      els.subTemp.textContent = "Min — · Avg — · Max —";
      els.subHumidity.textContent = "Min — · Avg — · Max —";
      els.subPm25.textContent = "Min — · Avg — · Max —";
      els.subPm10.textContent = "Min — · Avg — · Max —";
      els.subBattery.textContent = "Min — · Avg — · Max —";
    }

    const total = state.readings.length;
    els.readingCount.textContent = `${total} reading${total === 1 ? "" : "s"}`;
    els.exportLink.href = `/api/export.csv?range=${encodeURIComponent(state.range)}`;
  }

  function renderDualChart(container, points, seriesA, seriesB) {
    if (!points.length) {
      container.innerHTML = `<div class="chart-empty">No readings in this range yet.</div>`;
      return;
    }

    const W = 560;
    const H = 225;
    const pad = { top: 14, right: 44, bottom: 28, left: 42 };
    const innerW = W - pad.left - pad.right;
    const innerH = H - pad.top - pad.bottom;

    const valsA = points.map(seriesA.get);
    const valsB = points.map(seriesB.get);

    function bounds(vals, floorZero = false) {
      let min = Math.min(...vals);
      let max = Math.max(...vals);
      if (floorZero) min = Math.min(0, min);
      if (min === max) {
        const delta = Math.max(1, Math.abs(min) * 0.1 || 2);
        min = floorZero ? Math.max(0, min - delta) : min - delta;
        max = max + delta;
      } else {
        const span = max - min;
        min = floorZero ? Math.max(0, min - span * 0.1) : min - span * 0.12;
        max = max + span * 0.12;
      }
      return { min, max };
    }

    const bA = bounds(valsA, seriesA.floorZero);
    const bB = seriesB.sharedAxis ? bA : bounds(valsB, seriesB.floorZero);
    if (seriesB.sharedAxis) {
      const combined = bounds([...valsA, ...valsB], seriesA.floorZero);
      bA.min = combined.min;
      bA.max = combined.max;
      bB.min = combined.min;
      bB.max = combined.max;
    }

    const xAt = (idx) => points.length === 1
      ? pad.left + innerW / 2
      : pad.left + (idx / (points.length - 1)) * innerW;
    const yAt = (v, b) => pad.top + innerH - ((v - b.min) / (b.max - b.min)) * innerH;

    const pathFor = (vals, b) => vals
      .map((v, i) => `${i === 0 ? "M" : "L"}${xAt(i).toFixed(1)},${yAt(v, b).toFixed(1)}`)
      .join(" ");

    const gridLines = [0, 0.25, 0.5, 0.75, 1].map((frac) => {
      const y = pad.top + innerH * (1 - frac);
      const vA = bA.min + (bA.max - bA.min) * frac;
      const vB = bB.min + (bB.max - bB.min) * frac;
      return `
        <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="rgba(148,163,184,0.12)" stroke-width="1"/>
        <text x="${pad.left - 7}" y="${(y + 3).toFixed(1)}" text-anchor="end" fill="${seriesA.color}" font-size="10" font-family="ui-monospace, monospace">${seriesA.axisFmt(vA)}</text>
        ${seriesB.sharedAxis ? "" : `<text x="${W - pad.right + 7}" y="${(y + 3).toFixed(1)}" text-anchor="start" fill="${seriesB.color}" font-size="10" font-family="ui-monospace, monospace">${seriesB.axisFmt(vB)}</text>`}
      `;
    }).join("");

    const xTicks = (() => {
      const idxs = points.length === 1
        ? [0]
        : points.length === 2
          ? [0, 1]
          : [0, Math.floor((points.length - 1) / 2), points.length - 1];
      return [...new Set(idxs)].map((idx) => {
        const x = xAt(idx);
        const anchor = idx === 0 ? "start" : idx === points.length - 1 ? "end" : "middle";
        return `<text x="${x.toFixed(1)}" y="${H - 6}" text-anchor="${anchor}" fill="#8ea0b5" font-size="10" font-family="ui-monospace, monospace">${formatShortTime(points[idx].recorded_at)}</text>`;
      }).join("");
    })();

    const dotsA = valsA.map((v, i) =>
      `<circle cx="${xAt(i).toFixed(1)}" cy="${yAt(v, bA).toFixed(1)}" r="${points.length > 40 ? 2 : 3.4}" fill="${seriesA.color}" />`
    ).join("");
    const dotsB = valsB.map((v, i) =>
      `<circle cx="${xAt(i).toFixed(1)}" cy="${yAt(v, bB).toFixed(1)}" r="${points.length > 40 ? 2 : 3.4}" fill="${seriesB.color}" />`
    ).join("");

    const hoverTargets = points.map((pt, i) => {
      const x = xAt(i);
      const prevX = i === 0 ? pad.left : (xAt(i - 1) + x) / 2;
      const nextX = i === points.length - 1 ? W - pad.right : (x + xAt(i + 1)) / 2;
      return `<rect data-idx="${i}" x="${prevX.toFixed(1)}" y="${pad.top}" width="${Math.max(8, nextX - prevX).toFixed(1)}" height="${innerH}" fill="transparent" />`;
    }).join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
        ${gridLines}
        ${xTicks}
        ${points.length > 1 ? `<path d="${pathFor(valsA, bA)}" fill="none" stroke="${seriesA.color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>` : ""}
        ${points.length > 1 ? `<path d="${pathFor(valsB, bB)}" fill="none" stroke="${seriesB.color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>` : ""}
        ${dotsA}
        ${dotsB}
        <g class="hover-layer">${hoverTargets}</g>
      </svg>
    `;

    container.querySelectorAll(".hover-layer rect").forEach((rect) => {
      rect.addEventListener("mousemove", (evt) => {
        const idx = Number(rect.dataset.idx);
        const pt = points[idx];
        if (!pt) return;
        els.tooltip.innerHTML = `
          <div class="tt-time">${formatDateTime(pt.recorded_at)}</div>
          <div><strong style="color:${seriesA.color}">${seriesA.label}:</strong> ${seriesA.tooltipFmt(seriesA.get(pt))}</div>
          <div><strong style="color:${seriesB.color}">${seriesB.label}:</strong> ${seriesB.tooltipFmt(seriesB.get(pt))}</div>
        `;
        els.tooltip.classList.remove("hidden");
        const left = Math.min(window.innerWidth - 190, evt.clientX + 14);
        const top = Math.max(10, evt.clientY - 58);
        els.tooltip.style.left = `${left}px`;
        els.tooltip.style.top = `${top}px`;
      });
      rect.addEventListener("mouseleave", () => {
        els.tooltip.classList.add("hidden");
      });
    });
  }

  function renderCharts() {
    const chrono = [...state.readings].reverse();
    renderDualChart(
      els.chartClimate,
      chrono,
      {
        label: `Temp (°${state.unit})`,
        color: "#fb923c",
        get: (r) => tempNumber(r),
        axisFmt: (v) => `${v.toFixed(0)}°`,
        tooltipFmt: (v) => `${v.toFixed(1)}°${state.unit}`,
        floorZero: false,
      },
      {
        label: "Humidity",
        color: "#38bdf8",
        get: (r) => Number(r.relative_humidity_percent),
        axisFmt: (v) => `${v.toFixed(0)}%`,
        tooltipFmt: (v) => `${v.toFixed(1)}%`,
        floorZero: false,
      }
    );

    renderDualChart(
      els.chartPm,
      chrono,
      {
        label: "PM2.5",
        color: "#34d399",
        get: (r) => Number(r.pm2_5),
        axisFmt: (v) => `${Math.round(v)}`,
        tooltipFmt: (v) => `${v} µg/m³`,
        floorZero: true,
      },
      {
        label: "PM10",
        color: "#a78bfa",
        get: (r) => Number(r.pm10),
        axisFmt: (v) => `${Math.round(v)}`,
        tooltipFmt: (v) => `${v} µg/m³`,
        floorZero: true,
        sharedAxis: true,
      }
    );
  }

  function renderTable() {
    if (!state.readings.length) {
      els.readingsBody.innerHTML = `<tr><td colspan="8" class="empty-cell">No readings recorded yet.</td></tr>`;
      return;
    }

    els.readingsBody.innerHTML = state.readings.map((r) => {
      const aqi = classifyPm25(r.pm2_5);
      const bat = classifyBattery(r.battery_percent);
      const batCell = r.battery_percent != null
        ? `<span class="pill ${bat.level}">${r.battery_percent}%</span>`
        : "—";
      return `
        <tr>
          <td>${formatDateTime(r.recorded_at)}</td>
          <td>${formatTemp(r)}</td>
          <td>${Number(r.relative_humidity_percent).toFixed(1)}%</td>
          <td><span class="pill ${aqi.level}">${r.pm2_5} µg/m³</span></td>
          <td>${r.pm10} µg/m³</td>
          <td>${batCell}</td>
          <td>${r.device || r.address || "—"}</td>
          <td><button type="button" class="del-btn" data-id="${r.id}" title="Delete reading">✕</button></td>
        </tr>
      `;
    }).join("");

    els.readingsBody.querySelectorAll(".del-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.dataset.id;
        const res = await fetch(`/api/readings/${id}`, { method: "DELETE" });
        if (res.ok) {
          await loadReadings();
        }
      });
    });
  }

  function renderAll() {
    renderUnitControls();
    renderMeasureButton();
    renderSummary();
    renderCharts();
    renderTable();
  }

  async function loadReadings() {
    const res = await fetch(`/api/readings?range=${encodeURIComponent(state.range)}&limit=500`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.latest = data.latest;
    state.readings = data.readings || [];
    state.stats = data.stats || { count: 0 };
    if (data.settings?.temp_unit === "C" || data.settings?.temp_unit === "F") {
      state.unit = data.settings.temp_unit;
    }
    state.measureStatus = data.measure_status || { in_progress: false };
    renderAll();

    if (state.measureStatus.in_progress) {
      startStatusPolling();
    }
  }

  function startStatusPolling() {
    if (state.statusTimer) return;
    state.statusTimer = setInterval(async () => {
      renderMeasureButton();
      try {
        const res = await fetch("/api/status", { cache: "no-store" });
        if (!res.ok) return;
        const data = await res.json();
        const prevBusy = Boolean(state.measureStatus?.in_progress);
        state.measureStatus = data.measure_status || { in_progress: false };
        renderMeasureButton();

        if (prevBusy && !state.measureStatus.in_progress) {
          clearInterval(state.statusTimer);
          state.statusTimer = null;
          if (state.measureStatus.last_error) {
            showBanner(`Measurement failed: ${state.measureStatus.last_error}`, "error");
          } else {
            showBanner("New AirMon reading saved to SQLite.", "success", 5000);
          }
          await loadReadings();
        }
      } catch (_err) {
        // Ignore transient network errors while polling
      }
    }, 1000);
  }

  async function setUnit(unit) {
    if (unit !== "C" && unit !== "F") return;
    state.unit = unit;
    renderAll();
    try {
      await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ temp_unit: unit }),
      });
    } catch (_err) {
      // Keep UI updated even if offline
    }
  }

  async function triggerMeasurement() {
    showBanner("Scanning and measuring via Bluetooth LE (takes ~15–20 seconds)…", "info");
    try {
      const res = await fetch("/api/measure", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const data = await res.json();
      state.measureStatus = data.measure_status || { in_progress: true };
      renderMeasureButton();
      startStatusPolling();
    } catch (err) {
      showBanner(`Could not start measurement: ${err.message}`, "error");
    }
  }

  els.unitF.addEventListener("click", () => setUnit("F"));
  els.unitC.addEventListener("click", () => setUnit("C"));
  els.measureBtn.addEventListener("click", triggerMeasurement);

  document.querySelectorAll(".range-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      document.querySelectorAll(".range-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.range = btn.dataset.range;
      await loadReadings();
    });
  });

  loadReadings().catch((err) => {
    showBanner(`Failed to load readings: ${err.message}`, "error");
  });

  // Refresh periodically so CLI-logged readings appear automatically.
  state.pollTimer = setInterval(() => {
    if (!state.measureStatus?.in_progress) {
      loadReadings().catch(() => {});
    }
  }, 15000);
})();
