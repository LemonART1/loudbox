import { api, confirmDialog, createI18n, el, toast } from "./ui.js";
import { STRINGS } from "./strings.js";

const TOKEN = new URLSearchParams(location.search).get("t") ?? "";

let i18n;
let data = { files: [], selected: null, report: [] };
let selectedId = null;
let previewData = null;
let beforeWave = null;
let activeJob = false;
let previewTimer = null;
let outputFormat = "wav";
let outputFolder = "";

const PRESETS = {
  effects: { preset: "effects", normalize: true, target_lufs: -23, ceiling_db: -1, trim: true, trim_threshold_db: -50, trim_keep_ms: 30, fade_in_ms: 5, fade_out_ms: 15, mono: false, loop: false, loop_crossfade_ms: 1000 },
  music: { preset: "music", normalize: true, target_lufs: -14, ceiling_db: -1, trim: false, trim_threshold_db: -50, trim_keep_ms: 50, fade_in_ms: 50, fade_out_ms: 50, mono: false, loop: false, loop_crossfade_ms: 1000 },
  voice: { preset: "voice", normalize: true, target_lufs: -16, ceiling_db: -1, trim: true, trim_threshold_db: -45, trim_keep_ms: 100, fade_in_ms: 20, fade_out_ms: 30, mono: true, loop: false, loop_crossfade_ms: 1000 },
};
let settings = { ...PRESETS.music };

const t = (key, vars = {}) => i18n.t(key, vars);
const locale = () => (i18n.lang === "ru" ? "ru-RU" : "en-US");

function errorText(code) {
  const raw = String(code ?? "");
  const key = `err_${raw}`;
  if (STRINGS[i18n.lang]?.[key] || STRINGS.en?.[key]) return t(key);
  return raw ? `${t("error_generic")}: ${raw}` : t("error_generic");
}

async function call(name, body = {}) {
  try {
    return await api(name, body);
  } catch (error) {
    throw new Error(errorText(error.message));
  }
}

function formatNumber(value, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "-inf";
  return new Intl.NumberFormat(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(Number(value));
}

function formatDuration(sec) {
  const total = Math.max(0, Number(sec || 0));
  if (total < 10) return `${new Intl.NumberFormat(locale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(total)} s`;
  const minutes = Math.floor(total / 60);
  const seconds = Math.floor(total % 60);
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

function formatLoudness(value) {
  return value === null || value === undefined ? "-inf LUFS" : `${formatNumber(value, 1)} LUFS`;
}

function displayPath(path) {
  return String(path ?? "").replaceAll("/", "\\");
}

function formatPeak(analysis) {
  if (!analysis) return "-";
  return analysis.peak_dbfs === null || analysis.peak_dbfs === undefined ? "-inf dBFS" : `${formatNumber(analysis.peak_dbfs, 1)} dBFS`;
}

function promoBox() {
  return el("div", { class: "promo" },
    el("small", {}, t("promo_more")),
    el("a", { href: "https://modvault.space", target: "_blank", rel: "noopener" },
      el("b", {}, "ModVault"),
      el("span", {}, t("promo_modvault"))),
    el("a", { href: "https://vault3d.app", target: "_blank", rel: "noopener" },
      el("b", {}, "Vault 3D"),
      el("span", {}, t("promo_vault3d"))));
}

function player() {
  let node = document.getElementById("loudbox-player");
  if (!node) {
    node = el("audio", { id: "loudbox-player", preload: "auto", style: "display:none" });
    node.addEventListener("timeupdate", onPlayhead);
    node.addEventListener("ended", () => drawWaves(0));
    document.body.append(node);
  }
  return node;
}

function mediaUrl(mediaId) {
  return `/media/${encodeURIComponent(mediaId)}?t=${encodeURIComponent(TOKEN)}`;
}

function sidebar() {
  const list = el("div", { class: "side-list" });
  for (const file of data.files) {
    const selected = String(file.id) === String(selectedId ?? data.selected?.id);
    let badge;
    if (file.status === "error") badge = el("span", { class: "badge bad" }, t("status_error"));
    else if (file.analysis?.warnings?.includes("clipping")) badge = el("span", { class: "badge bad" }, t("warning_clipping"));
    else if (file.analysis?.warnings?.includes("too_quiet")) badge = el("span", { class: "badge warn" }, t("warning_too_quiet"));
    else if (file.analysis) badge = el("span", { class: "badge ok" }, t("status_ok"));
    else badge = el("span", { class: "badge" }, t("status_pending"));
    list.append(el("button", {
      class: selected ? "nav on" : "nav",
      onclick: () => selectFile(file.id),
    }, el("span", { class: "file-name-btn" }, file.name), badge));
  }
  return el("aside", { class: "side" },
    el("div", { class: "brand" }, el("i", {}, "L"), el("span", {}, "loudbox")),
    el("div", { class: "side-title" }, t("files")),
    list,
    el("button", { class: "btn side-add", onclick: addFiles }, t("add_files")),
    el("button", { class: "btn ghost", onclick: addFolder }, t("add_folder")),
    i18n.switcher(() => render()),
    promoBox());
}

async function reload() {
  try {
    data = await call("state", { file_id: selectedId });
    if (data.selected?.id) selectedId = String(data.selected.id);
    render();
    if (selectedId) await loadWaveform();
  } catch (error) {
    toast(error.message, true);
    render();
  }
}

async function selectFile(fileId) {
  selectedId = String(fileId);
  previewData = null;
  beforeWave = null;
  player().pause();
  await reload();
}

function showProgressOverlay(titleKey) {
  const bar = el("i", { style: "width:5%" });
  const text = el("div", { class: "progress-path" }, "");
  const overlay = el("div", { class: "overlay" },
    el("div", { class: "dialog progress-box", role: "dialog", "aria-modal": "true" },
      el("h2", {}, t(titleKey)),
      el("div", { class: "progress" }, bar),
      text));
  document.body.append(overlay);
  return {
    overlay,
    update(job) {
      const percent = job.total > 0 ? Math.round((job.current / job.total) * 100) : 0;
      bar.classList.toggle("indeterminate", !(job.total > 0));
      if (job.total > 0) bar.style.width = `${Math.max(3, percent)}%`;
      text.textContent = job.path ? `${job.current} / ${job.total} · ${job.path}` : `${job.current}`;
    },
    close() { overlay.remove(); },
  };
}

async function pollJob(job, titleKey) {
  activeJob = true;
  const progress = showProgressOverlay(titleKey);
  try {
    let current = job;
    for (;;) {
      progress.update(current);
      if (current.phase === "done" || current.phase === "error") return current;
      await new Promise((resolve) => setTimeout(resolve, 350));
      current = await call("job_status", { job_id: current.id });
    }
  } finally {
    progress.close();
    activeJob = false;
  }
}

async function addFiles() {
  try {
    const result = await call("pick_files", { title: t("pick_files_title"), filter_label: t("audio_filter") });
    if (result.job) {
      if (result.state) data = result.state;
      const job = await pollJob(result.job, "progress_analyzing");
      if (job.phase === "done") toast(t("analyzing_done"));
      await reload();
    }
  } catch (error) {
    toast(error.message, true);
  }
}

async function addFolder() {
  try {
    const result = await call("pick_folder", { title: t("pick_folder_title") });
    if (result.job) {
      if (result.state) data = result.state;
      const job = await pollJob(result.job, "progress_analyzing");
      if (job.phase === "done") toast(t("analyzing_done"));
      await reload();
    }
  } catch (error) {
    toast(error.message, true);
  }
}

function optionsPayload() {
  return {
    target_lufs: settings.normalize ? Number(settings.target_lufs) : null,
    ceiling_db: Number(settings.ceiling_db),
    trim: Boolean(settings.trim),
    trim_threshold_db: Number(settings.trim_threshold_db),
    trim_keep_ms: Number(settings.trim_keep_ms),
    fade_in_ms: Number(settings.fade_in_ms),
    fade_out_ms: Number(settings.fade_out_ms),
    mono: Boolean(settings.mono),
    loop: Boolean(settings.loop),
    loop_crossfade_ms: Number(settings.loop_crossfade_ms),
  };
}

async function refreshPreview() {
  if (!selectedId || activeJob) return;
  const file = data.files.find((item) => String(item.id) === String(selectedId));
  if (!file || file.status !== "ok") return;
  try {
    previewData = await call("preview", { file_id: selectedId, options: optionsPayload() });
    drawWaves(0);
  } catch (error) {
    previewData = null;
    toast(error.message, true);
    drawWaves(0);
  }
}

function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => refreshPreview(), 350);
}

async function loadWaveform() {
  if (!selectedId) return;
  try {
    beforeWave = await call("waveform", { file_id: selectedId, buckets: 900 });
  } catch (error) {
    beforeWave = null;
    toast(error.message, true);
  }
  drawWaves(0);
  schedulePreview();
}

function drawWave(canvas, wave, color, cursorFrac) {
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  const width = Math.max(300, Math.round(rect.width * 2));
  const height = Math.max(120, Math.round(rect.height * 2));
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#101014";
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = "rgba(164,164,173,.25)";
  ctx.beginPath();
  ctx.moveTo(0, height / 2);
  ctx.lineTo(width, height / 2);
  ctx.stroke();
  if (!wave?.min?.length) return;
  ctx.fillStyle = color;
  const step = width / wave.min.length;
  for (let i = 0; i < wave.min.length; i += 1) {
    const x = i * step;
    const y1 = (1 - wave.max[i]) * height / 2;
    const y2 = (1 - wave.min[i]) * height / 2;
    ctx.fillRect(x, y1, Math.max(1, step * 0.55), Math.max(1, y2 - y1));
  }
  if (cursorFrac > 0 && cursorFrac <= 1) {
    ctx.strokeStyle = "#f8d34a";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(cursorFrac * width, 0);
    ctx.lineTo(cursorFrac * width, height);
    ctx.stroke();
  }
}

function drawWaves(cursorFrac) {
  drawWave(document.querySelector("#beforeWave"), beforeWave, "#a4a4ad", cursorFrac);
  drawWave(document.querySelector("#afterWave"), previewData?.after_wave, "#f8d34a", cursorFrac);
}

function onPlayhead() {
  const audio = player();
  const frac = audio.duration > 0 ? audio.currentTime / audio.duration : 0;
  drawWaves(frac);
}

function playMedia(mediaId, loop = false) {
  const audio = player();
  audio.loop = Boolean(loop);
  audio.src = mediaUrl(mediaId);
  audio.play().catch(() => toast(errorText("media_not_found"), true));
}

function waveCard(titleKey, canvasId, buttonLabel, onclick) {
  return el("section", { class: "card wave-card" },
    el("div", { class: "wave-head" },
      el("h3", {}, t(titleKey)),
      el("button", { class: "btn", onclick }, buttonLabel)),
    el("canvas", { id: canvasId, class: "wave", "aria-label": t("waveform_label") }));
}

function numberField(label, key, step = "1") {
  const input = el("input", {
    type: "number",
    step,
    value: String(settings[key]),
    onchange: (event) => {
      settings[key] = Number(event.target.value);
      settings.preset = "custom";
      schedulePreview();
      renderControlsPresetOnly();
    },
  });
  return el("div", { class: "field" }, el("span", {}, label), input);
}

function checkField(label, key, after) {
  const input = el("input", {
    type: "checkbox",
    onchange: (event) => {
      settings[key] = event.target.checked;
      settings.preset = "custom";
      if (after) after(event.target.checked);
      schedulePreview();
      renderControlsPresetOnly();
    },
  });
  if (settings[key]) input.checked = true;
  return el("label", { class: "check-row" }, input, el("span", {}, label));
}

function renderControlsPresetOnly() {
  document.querySelectorAll("[data-preset]").forEach((node) => {
    const active = node.getAttribute("data-preset") === settings.preset;
    node.classList.toggle("on", active);
    node.setAttribute("aria-pressed", active ? "true" : "false");
  });
}

function controlsCard() {
  const presetButtons = ["effects", "music", "voice", "custom"].map((name) => el("button", {
    class: settings.preset === name ? "chip-btn on" : "chip-btn",
    "data-preset": name,
    "aria-pressed": settings.preset === name ? "true" : "false",
    onclick: () => {
      if (name !== "custom") settings = { ...PRESETS[name] };
      else settings.preset = "custom";
      render();
      schedulePreview();
    },
  }, t(`preset_${name}`)));

  const outputSelect = el("select", {
    onchange: (event) => { outputFormat = event.target.value; },
  },
    el("option", { value: "wav", selected: outputFormat === "wav" ? "" : null }, t("format_wav")),
    el("option", { value: "ogg", selected: outputFormat === "ogg" ? "" : null }, t("format_ogg")));

  const folderInput = el("input", { type: "text", value: outputFolder, placeholder: "" });
  folderInput.addEventListener("change", (event) => { outputFolder = event.target.value.trim(); });

  return el("section", { class: "card" },
    el("h2", {}, t("controls")),
    el("div", { class: "chips" }, presetButtons),
    el("div", { class: "controls-grid" },
      checkField(t("normalize"), "normalize"),
      numberField(t("target_lufs"), "target_lufs", "0.5"),
      numberField(t("ceiling_db"), "ceiling_db", "0.5"),
      checkField(t("trim_silence"), "trim"),
      numberField(t("threshold_db"), "trim_threshold_db", "1"),
      numberField(t("keep_ms"), "trim_keep_ms", "10"),
      numberField(t("fade_in"), "fade_in_ms", "5"),
      numberField(t("fade_out"), "fade_out_ms", "5"),
      checkField(t("mono"), "mono"),
      checkField(t("seamless_loop"), "loop"),
      numberField(t("crossfade_ms"), "loop_crossfade_ms", "50"),
      el("button", {
        class: "btn",
        disabled: previewData?.media_id ? null : "",
        onclick: () => { if (previewData?.media_id) playMedia(previewData.media_id, true); },
      }, t("loop_listen"))),
    el("div", { class: "output-grid" },
      el("div", { class: "field" }, el("span", {}, t("output_format")), outputSelect),
      el("div", { class: "field" }, el("span", {}, t("output_folder")),
        el("div", { class: "row" }, folderInput,
          el("button", {
            class: "btn ghost",
            onclick: async () => {
              try {
                const result = await call("pick_output_folder", { title: t("output_folder") });
                if (result.path) {
                  outputFolder = result.path;
                  folderInput.value = result.path;
                }
              } catch (error) { toast(error.message, true); }
            },
          }, t("browse"))))),
    el("p", { class: "span-muted" }, t("output_folder_hint")));
}

function filesTable() {
  const rows = data.files.map((file) => {
    const a = file.analysis;
    const warnings = [];
    if (a?.warnings?.includes("clipping")) warnings.push(el("span", { class: "badge bad" }, t("warning_clipping")));
    if (a?.warnings?.includes("too_quiet")) warnings.push(el("span", { class: "badge warn" }, t("warning_too_quiet")));
    const status = file.status === "error"
      ? el("span", { class: "badge bad" }, t("status_error"))
      : file.status === "ok"
        ? el("span", { class: "badge ok" }, t("status_ok"))
        : el("span", { class: "badge" }, t("status_pending"));
    return el("tr", { style: String(file.id) === String(selectedId) ? "background:#1b1b22" : "" },
      el("td", {},
        el("button", { class: "btn ghost", style: "padding:2px 4px", onclick: () => selectFile(file.id) }, file.name),
        file.status === "error" ? el("div", { class: "file-error" }, errorText(file.error)) : null),
      el("td", { class: "num" }, a ? formatDuration(a.duration) : "-"),
      el("td", { class: "num" }, a ? formatLoudness(a.loudness_lufs) : "-"),
      el("td", { class: "num" }, a ? formatPeak(a) : "-"),
      el("td", { class: "num" }, a ? `${formatDuration(a.silence_start)} / ${formatDuration(a.silence_end)}` : "-"),
      el("td", {}, warnings),
      el("td", {}, status));
  });
  return el("section", { class: "card" },
    el("table", { class: "table" },
      el("thead", {}, el("tr", {},
        el("th", {}, t("col_name")),
        el("th", { class: "num" }, t("col_duration")),
        el("th", { class: "num" }, t("col_loudness")),
        el("th", { class: "num" }, t("col_peak")),
        el("th", { class: "num" }, t("col_silence")),
        el("th", {}, t("col_warnings")),
        el("th", {}, t("col_status")))),
      el("tbody", {}, rows)));
}

function reportCard() {
  const rows = (data.report ?? []).map((row) => {
    if (row.status === "error") {
      return el("tr", {},
        el("td", {}, row.name || row.path || ""),
        el("td", { colspan: "4" }, el("span", { class: "badge bad" }, t("status_error"))),
        el("td", {}, errorText(row.error)));
    }
    const before = row.before ?? {};
    const after = row.after ?? {};
    return el("tr", {},
      el("td", {}, row.name),
      el("td", { class: "num" }, `${formatLoudness(before.loudness_lufs)} → ${formatLoudness(after.loudness_lufs)}`),
      el("td", { class: "num" }, `${formatPeak(before)} → ${formatPeak(after)}`),
      el("td", { class: "num" }, `${formatDuration(before.duration)} → ${formatDuration(after.duration)}`),
      el("td", {}, row.output_path ? displayPath(String(row.output_path).split(/[\\/]/).pop()) : "-"));
  });
  const firstOutput = (data.report ?? []).find((row) => row.output_path)?.output_path;
  const headerRow = [el("h2", {}, t("report_title"))];
  if (firstOutput) {
    const folder = String(firstOutput).replace(/[\\/][^\\/]+$/, "");
    headerRow.push(el("button", {
      class: "btn ghost",
      onclick: async () => {
        try { await call("open_folder", { path: folder }); } catch (error) { toast(error.message, true); }
      },
    }, t("open_folder")));
  }
  return el("section", { class: "card" },
    el("div", { class: "wave-head" }, headerRow),
    el("table", { class: "table" },
      el("thead", {}, el("tr", {},
        el("th", {}, t("col_name")),
        el("th", { class: "num" }, t("col_loudness")),
        el("th", { class: "num" }, t("col_peak")),
        el("th", { class: "num" }, t("col_duration")),
        el("th", {}, t("col_result")))),
      el("tbody", {}, rows)));
}

async function processFlow() {
  const okFiles = data.files.filter((file) => file.status === "ok");
  if (!okFiles.length) return;
  const ok = await confirmDialog(t("confirm_process_title"), t("confirm_process_text", { count: okFiles.length }), t("process_all"), t("cancel"));
  if (!ok) return;
  try {
    const job = await pollJob(await call("process_files", {
      file_ids: okFiles.map((file) => file.id),
      options: optionsPayload(),
      output_format: outputFormat,
      output_dir: outputFolder,
    }), "progress_processing");
    if (job.phase === "done") toast(t("processing_done"));
    else toast(errorText(job.error), true);
    await reload();
  } catch (error) {
    toast(error.message, true);
    await reload();
  }
}

function mainArea() {
  const game = data.selected;
  if (!data.files.length) {
    return el("main", { class: "main" },
      el("header", { class: "head" }, el("div", {}, el("h1", {}, t("app_name")))),
      el("div", { class: "content" },
        el("div", { class: "empty" },
          el("b", {}, t("no_files_title")),
          el("p", {}, t("no_files_text")),
          el("button", { class: "btn primary big", onclick: addFiles }, t("add_files")))),
      el("footer", { class: "foot" }, el("span", {}, "")));
  }
  const a = game?.analysis;
  const okCount = data.files.filter((file) => file.status === "ok").length;
  return el("main", { class: "main" },
    el("header", { class: "head" },
      el("div", {},
        el("h1", {}, game.name),
        el("p", {}, displayPath(game.path))),
      el("div", { class: "row" },
        el("button", {
          class: "btn ghost",
          onclick: async () => {
            const folder = String(game.path).replace(/[\\/][^\\/]+$/, "");
            try { await call("open_folder", { path: folder }); } catch (error) { toast(error.message, true); }
          },
        }, t("open_folder")))),
    el("div", { class: "content" },
      a ? el("div", { class: "stats" },
        el("div", { class: "stat" }, el("b", {}, formatDuration(a.duration)), el("span", {}, t("stat_duration"))),
        el("div", { class: "stat" }, el("b", {}, formatLoudness(a.loudness_lufs)), el("span", {}, t("stat_loudness"))),
        el("div", { class: "stat" }, el("b", {}, formatPeak(a)), el("span", {}, t("stat_peak"))),
        el("div", { class: "stat" }, el("b", {}, formatDuration(a.silence_start)), el("span", {}, t("stat_silence_start"))),
        el("div", { class: "stat" }, el("b", {}, formatDuration(a.silence_end)), el("span", {}, t("stat_silence_end")))) : null,
      filesTable(),
      waveCard("before", "beforeWave", t("listen"), () => playMedia(game.id, false)),
      waveCard("after", "afterWave", t("listen"), () => { if (previewData?.media_id) playMedia(previewData.media_id, false); }),
      controlsCard(),
      data.report?.length ? reportCard() : null),
    el("footer", { class: "foot" },
      el("span", {}, `${okCount} / ${data.files.length}`),
      el("button", { class: "btn primary big", disabled: !okCount || activeJob ? "" : null, onclick: processFlow }, t("process_all"))));
}

function render() {
  document.title = t("app_name");
  document.getElementById("app").replaceChildren(el("div", { class: "app" }, sidebar(), mainArea()));
  requestAnimationFrame(() => drawWaves(0));
}

i18n = await createI18n(STRINGS);
player();
await reload();
