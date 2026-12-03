import { build } from "esbuild";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const outDir = resolve(__dirname, "dist");
mkdirSync(outDir, { recursive: true });

const result = await build({
  entryPoints: [resolve(__dirname, "src/app.ts")],
  bundle: true,
  format: "esm",
  target: "es2022",
  minify: true,
  write: false,
});

const jsCode = result.outputFiles[0].text.replace(/<\/script>/gi, "<\\/script>");

const css = `
:root {
  --bg-primary: var(--color-background-primary, #ffffff);
  --bg-secondary: var(--color-background-secondary, #f7f8fa);
  --bg-tertiary: var(--color-background-tertiary, #eef1f5);
  --text-primary: var(--color-text-primary, #171a1f);
  --text-secondary: var(--color-text-secondary, #5c6470);
  --text-tertiary: var(--color-text-tertiary, #88919e);
  --border-primary: var(--color-border-primary, rgba(120, 130, 145, 0.22));
  --border-subtle: rgba(120, 130, 145, 0.14);
  --accent: #f9ab00;
  --accent-strong: #e37400;
  --accent-soft: rgba(249, 171, 0, 0.14);
  --ok: var(--color-text-success, #16803c);
  --ok-bg: var(--color-background-success, rgba(22, 128, 60, 0.13));
  --warn: var(--color-text-warning, #b45309);
  --warn-bg: var(--color-background-warning, rgba(245, 158, 11, 0.16));
  --danger: var(--color-text-danger, #c5221f);
  --danger-bg: var(--color-background-danger, rgba(197, 34, 31, 0.13));
  --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.04);
  --font: var(--font-sans, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, "Cascadia Code", monospace;
}

@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg-primary: var(--color-background-primary, #15171c);
    --bg-secondary: var(--color-background-secondary, #1c1f26);
    --bg-tertiary: var(--color-background-tertiary, #252933);
    --text-primary: var(--color-text-primary, #eef1f6);
    --text-secondary: var(--color-text-secondary, #9aa3b2);
    --text-tertiary: var(--color-text-tertiary, #6d7686);
    --border-primary: var(--color-border-primary, rgba(160, 175, 195, 0.18));
    --border-subtle: rgba(160, 175, 195, 0.1);
    --ok: var(--color-text-success, #4ade80);
    --ok-bg: var(--color-background-success, rgba(74, 222, 128, 0.14));
    --warn: var(--color-text-warning, #fbbf24);
    --warn-bg: var(--color-background-warning, rgba(251, 191, 36, 0.15));
    --danger: var(--color-text-danger, #f87171);
    --danger-bg: var(--color-background-danger, rgba(248, 113, 113, 0.15));
  }
}

:root[data-theme="dark"] {
  --bg-primary: var(--color-background-primary, #15171c);
  --bg-secondary: var(--color-background-secondary, #1c1f26);
  --bg-tertiary: var(--color-background-tertiary, #252933);
  --text-primary: var(--color-text-primary, #eef1f6);
  --text-secondary: var(--color-text-secondary, #9aa3b2);
  --text-tertiary: var(--color-text-tertiary, #6d7686);
  --border-primary: var(--color-border-primary, rgba(160, 175, 195, 0.18));
  --border-subtle: rgba(160, 175, 195, 0.1);
  --ok: var(--color-text-success, #4ade80);
  --ok-bg: var(--color-background-success, rgba(74, 222, 128, 0.14));
  --warn: var(--color-text-warning, #fbbf24);
  --warn-bg: var(--color-background-warning, rgba(251, 191, 36, 0.15));
  --danger: var(--color-text-danger, #f87171);
  --danger-bg: var(--color-background-danger, rgba(248, 113, 113, 0.15));
}

* { box-sizing: border-box; }

html, body {
  margin: 0;
  padding: 0;
  background: var(--bg-primary);
  color: var(--text-primary);
  font-family: var(--font);
  font-size: 13px;
  line-height: 1.45;
  -webkit-font-smoothing: antialiased;
}

.shell {
  max-width: 920px;
  margin: 0 auto;
  padding: 12px 14px 18px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.ico { width: 14px; height: 14px; flex-shrink: 0; }
.ico-sm { width: 12px; height: 12px; flex-shrink: 0; }

/* Header */
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.brand {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}

.brand-logo {
  width: 30px;
  height: 30px;
  flex-shrink: 0;
}

.brand-row {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.brand-title {
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.brand-sub, .tiny-label {
  font-size: 11.5px;
  color: var(--text-secondary);
}

.controls {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

/* Segmented Tabs */
.tab-bar {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  padding: 3px;
  border-radius: 10px;
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
}

.tab-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 6px 10px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 550;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}

.tab-btn:hover {
  color: var(--text-primary);
}

.tab-active {
  background: var(--bg-primary);
  color: var(--text-primary);
  border-color: var(--border-primary);
  box-shadow: var(--shadow-sm);
  font-weight: 650;
}

.tab-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 17px;
  height: 17px;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--accent-strong);
  color: #fff;
  font-size: 10.5px;
  font-weight: 700;
}

/* Cards */
.card {
  background: var(--bg-secondary);
  border: 1px solid var(--border-primary);
  border-radius: 12px;
  padding: 13px 14px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.card-title {
  font-size: 13.5px;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.account-chip {
  display: flex;
  align-items: center;
  gap: 9px;
}

.avatar {
  width: 28px;
  height: 28px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent-strong);
  border: 1px solid rgba(227, 116, 0, 0.3);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 12.5px;
  flex-shrink: 0;
}

.count-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--bg-tertiary);
  color: var(--text-secondary);
  font-size: 11px;
  font-weight: 650;
}

/* KPI Grid */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.kpi-grid-hero {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.kpi-balance-hero {
  grid-column: 1 / -1;
}

.kpi-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.kpi-balance-main {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.expiry-inline {
  font-size: 11px;
  font-weight: 550;
  padding: 2px 7px;
  border-radius: 999px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.expiry-normal {
  background: var(--bg-secondary);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
}

.expiry-warn {
  background: var(--warn-bg);
  color: var(--warn);
}

.expiry-danger {
  background: var(--danger-bg);
  color: var(--danger);
}

.expiry-link {
  background: transparent;
  border: 1px dashed var(--border-primary);
  color: var(--text-secondary);
  cursor: pointer;
  font-family: inherit;
}
.expiry-link:hover {
  color: var(--text-primary);
  border-color: var(--accent-strong);
}

@media (max-width: 340px) {
  .kpi-grid, .kpi-grid-hero {
    grid-template-columns: 1fr;
  }
}

.kpi {
  background: var(--bg-primary);
  border: 1px solid var(--border-primary);
  border-radius: 10px;
  padding: 10px 11px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.kpi-burning {
  border-color: rgba(245, 158, 11, 0.45);
  background: linear-gradient(180deg, var(--warn-bg), var(--bg-primary) 55%);
}

.kpi-label {
  font-size: 11px;
  font-weight: 550;
  color: var(--text-secondary);
}

.kpi-value {
  font-size: 19px;
  font-weight: 750;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.025em;
  line-height: 1.2;
}

.kpi-unit {
  font-size: 11.5px;
  font-weight: 550;
  color: var(--text-secondary);
}

.kpi-sub {
  font-size: 11px;
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.progress-track {
  height: 4px;
  width: 100%;
  border-radius: 999px;
  background: var(--bg-tertiary);
  overflow: hidden;
  margin: 3px 0 1px;
}

.progress-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--ok);
  transition: width 0.3s ease;
}
.progress-fill.tone-warn { background: var(--warn); }
.progress-fill.tone-danger { background: var(--danger); }

.tone-ok { color: var(--ok); }
.tone-warn { color: var(--warn); }
.tone-danger { color: var(--danger); }

/* Renewal & Eligible Chips */
.renewal-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border-radius: 9px;
  background: var(--bg-primary);
  border: 1px solid var(--border-subtle);
  font-size: 11.5px;
  color: var(--text-secondary);
}

.renewal-text {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.renewal-text strong { color: var(--text-primary); }

.renewal-edit {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  width: 100%;
}

.eligible-row {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}

.mini-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--bg-primary);
  border: 1px solid var(--border-primary);
  color: var(--text-secondary);
  font-size: 10.5px;
  font-weight: 600;
}

.mini-chip-tpu {
  border-color: rgba(0, 123, 131, 0.35);
  color: #0d9488;
}

/* Dynamic Models & Pricing Grid */
.pricing-section {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding-top: 2px;
}

.pricing-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.pricing-title {
  font-size: 12px;
  font-weight: 650;
  color: var(--text-primary);
}

.pricing-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(122px, 1fr));
  gap: 6px;
}

.pricing-tile {
  display: flex;
  flex-direction: column;
  gap: 4px;
  text-align: left;
  padding: 7px 8px;
  border-radius: 9px;
  border: 1px solid var(--border-primary);
  background: var(--bg-primary);
  color: var(--text-primary);
  font-family: inherit;
  cursor: pointer;
  transition: border-color 0.15s ease, transform 0.1s ease;
}

.pricing-tile:hover {
  border-color: var(--accent-strong);
}

.pricing-tile-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
}

.pricing-rates {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.pricing-rate {
  font-size: 11.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pricing-rate-hm {
  font-size: 10.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rate-tier-lbl {
  font-weight: 500;
  color: var(--text-secondary);
}

.pricing-sub {
  font-size: 10.5px;
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rate-src-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 5px;
  border-radius: 999px;
  font-size: 9.5px;
  font-weight: 650;
  background: var(--bg-tertiary);
  color: var(--text-secondary);
}

.rate-src-live {
  background: var(--ok-bg);
  color: var(--ok);
}

.ineligible-row {
  padding: 2px 2px 0;
  opacity: 0.85;
}

/* Create Drawer */
.create-box {
  background: var(--bg-primary);
  border: 1px solid var(--border-primary);
  border-radius: 10px;
  padding: 11px 12px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.create-section-label {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-secondary);
}

.hw-picker {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.hw-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 8px;
  border: 1px solid var(--border-primary);
  background: var(--bg-secondary);
  color: var(--text-primary);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease, transform 0.1s ease;
}

.hw-chip:hover:not(:disabled) {
  border-color: var(--accent-strong);
}

.hw-chip-selected {
  border-color: var(--accent-strong);
  background: var(--accent-soft);
  color: var(--text-primary);
  box-shadow: 0 0 0 1px var(--accent-strong);
}

.hw-chip-dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
}

.hw-chip-vram {
  font-size: 10.5px;
  font-weight: 500;
  color: var(--text-secondary);
}

.create-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.spec-preview-bar {
  background: var(--bg-secondary);
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  padding: 7px 10px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.spec-preview-metrics {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  font-size: 12px;
}

.create-fields {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.field-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.field-col {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.field-label {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-secondary);
  min-width: 58px;
}

.toggle-grid {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.label-disabled {
  opacity: 0.65;
  cursor: not-allowed;
}

.advanced-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  align-self: flex-start;
  padding: 4px 8px;
  border: 1px dashed var(--border-primary);
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 550;
  cursor: pointer;
}
.advanced-toggle:hover:not(:disabled) {
  color: var(--text-primary);
  border-color: var(--accent-strong);
}

.advanced-box {
  background: var(--bg-secondary);
  border: 1px solid var(--border-subtle);
  border-radius: 9px;
  padding: 9px 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.mini-textarea {
  width: 100%;
  resize: vertical;
  padding: 6px 8px;
  border-radius: 7px;
  border: 1px solid var(--border-primary);
  background: var(--bg-primary);
  color: var(--text-primary);
  font-family: var(--mono);
  font-size: 11.5px;
  line-height: 1.45;
}
.mini-textarea:focus {
  outline: none;
  border-color: var(--accent-strong);
}

.btn-sub-tag {
  font-size: 10.5px;
  font-weight: 500;
  color: var(--text-secondary);
  margin-left: 2px;
}

/* Live Hardware Specs Telemetry Panel */
.specs-panel {
  background: var(--bg-secondary);
  border: 1px solid var(--border-subtle);
  border-radius: 9px;
  padding: 8px 9px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.specs-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(115px, 1fr));
  gap: 7px;
}

.spec-tile {
  background: var(--bg-primary);
  border: 1px solid var(--border-subtle);
  border-radius: 7px;
  padding: 6px 8px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.spec-tile-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 4px;
  flex-wrap: wrap;
}

.spec-label {
  font-size: 10.5px;
  font-weight: 600;
  color: var(--text-secondary);
}

.spec-val {
  font-size: 11.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.spec-sub {
  font-size: 10.5px;
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.specs-env-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-wrap: wrap;
}

.specs-env-tags {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}

.specs-fallback {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 6px 9px;
  border-radius: 8px;
  background: var(--bg-secondary);
  border: 1px dashed var(--border-primary);
}

.specs-fallback-info {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}

/* Runtime Cards */
.list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.runtime-card {
  background: var(--bg-primary);
  border: 1px solid var(--border-primary);
  border-left-width: 3px;
  border-radius: 10px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.accent-cpu { border-left-color: #64748b; }
.accent-t4 { border-left-color: #2563eb; }
.accent-mid { border-left-color: #16a34a; }
.accent-high { border-left-color: #9333ea; }
.accent-tpu { border-left-color: #0d9488; }

.runtime-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.runtime-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11px;
  color: var(--text-secondary);
}

.meta-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border-radius: 6px;
  background: var(--bg-secondary);
  border: 1px solid var(--border-subtle);
}

.meta-chip code {
  font-family: var(--mono);
  font-size: 10.5px;
}

.icon-inline-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 1px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}
.icon-inline-btn:hover { color: var(--text-primary); }

.runtime-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 6px;
  border-top: 1px solid var(--border-subtle);
}

.confirm-hint { color: var(--danger); }

.empty-card {
  background: var(--bg-primary);
  border: 1px dashed var(--border-primary);
  border-radius: 10px;
  padding: 13px 12px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.empty-title {
  font-size: 12.5px;
  font-weight: 600;
}

.empty-desc {
  font-size: 11.5px;
  color: var(--text-secondary);
}

.quick-launch-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 2px;
}

/* Badges & Pills */
.item-top {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.item-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.item-title {
  font-weight: 650;
  word-break: break-all;
}

.pill, .tag, .hw-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.35;
}

.pill-ok { background: var(--ok-bg); color: var(--ok); }
.pill-warn { background: var(--warn-bg); color: var(--warn); }
.pill-danger { background: var(--danger-bg); color: var(--danger); }
.pill-muted { background: var(--bg-tertiary); color: var(--text-secondary); }

.tag {
  background: var(--bg-tertiary);
  color: var(--text-secondary);
  font-weight: 550;
}

.hw-badge { color: #fff; font-weight: 700; letter-spacing: 0.01em; }
.badge-cpu { background: #64748b; }
.badge-t4 { background: #2563eb; }
.badge-mid-gpu { background: #16a34a; }
.badge-high-gpu { background: #9333ea; }
.badge-tpu { background: #0d9488; }

.pulse-dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  display: inline-block;
}
.pulse-ok { background: var(--ok); }
.pulse-warn {
  background: var(--warn);
  animation: pulseAnim 1.6s ease-in-out infinite;
}

@keyframes pulseAnim {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.45; transform: scale(0.8); }
}

.is-spinning svg {
  animation: spinAnim 0.8s linear infinite;
}

@keyframes spinAnim {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

/* Buttons & Inputs */
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  border: 1px solid var(--border-primary);
  background: var(--bg-primary);
  color: var(--text-primary);
  border-radius: 8px;
  padding: 6px 11px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  font-family: inherit;
  transition: opacity 0.15s ease, background 0.15s ease, border-color 0.15s ease;
}
.btn:hover:not(:disabled) { opacity: 0.88; }
.btn:disabled { opacity: 0.48; cursor: not-allowed; }
.btn-sm { padding: 4px 9px; font-size: 11.5px; border-radius: 7px; }

.btn-primary {
  background: linear-gradient(135deg, #f59e0b, #e37400);
  border-color: #d97706;
  color: #fff;
}
.btn-accent {
  background: #2563eb;
  border-color: #2563eb;
  color: #fff;
}
.btn-secondary {
  background: var(--bg-tertiary);
}
.btn-ghost {
  background: transparent;
  border-color: transparent;
  color: var(--text-secondary);
}
.btn-ghost:hover:not(:disabled) {
  background: var(--bg-tertiary);
  color: var(--text-primary);
  opacity: 1;
}
.btn-danger {
  background: var(--danger);
  border-color: var(--danger);
  color: #fff;
}
.btn-outline-danger {
  background: transparent;
  border-color: rgba(197, 34, 31, 0.45);
  color: var(--danger);
}
.btn-outline-danger:hover:not(:disabled) {
  background: var(--danger-bg);
  opacity: 1;
}

.link-btn {
  background: none;
  border: none;
  color: var(--text-secondary);
  font-size: 11.5px;
  font-weight: 550;
  cursor: pointer;
  padding: 2px 4px;
  font-family: inherit;
}
.link-btn:hover { color: var(--text-primary); text-decoration: underline; }

.code-input, .select-input {
  padding: 6px 9px;
  border-radius: 8px;
  border: 1px solid var(--border-primary);
  background: var(--bg-primary);
  color: var(--text-primary);
  font-size: 12px;
}

.code-input {
  flex: 1;
  min-width: 150px;
  font-family: var(--mono);
}

.select-input {
  font-family: inherit;
}

.select-grow {
  flex: 1;
  min-width: 150px;
}

.code-input:focus, .select-input:focus, .console-textarea:focus {
  outline: none;
  border-color: var(--accent-strong);
}

.create-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.create-footer {
  justify-content: space-between;
}

.checkbox-label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: var(--text-secondary);
  cursor: pointer;
}

/* Direct Console */
.console-target-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.console-target-left {
  display: flex;
  align-items: center;
  gap: 7px;
  flex: 1;
  min-width: 200px;
}

.preset-row {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}

.preset-chip {
  border: 1px solid var(--border-primary);
  background: var(--bg-primary);
  color: var(--text-secondary);
  border-radius: 999px;
  padding: 3px 9px;
  font-size: 11px;
  font-family: inherit;
  font-weight: 550;
  cursor: pointer;
}
.preset-chip:hover {
  border-color: var(--accent-strong);
  color: var(--text-primary);
}

.editor-box {
  border: 1px solid var(--border-primary);
  border-radius: 10px;
  background: var(--bg-primary);
  overflow: hidden;
}

.editor-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 5px 10px;
  background: var(--bg-tertiary);
  border-bottom: 1px solid var(--border-subtle);
}

.console-textarea {
  width: 100%;
  min-height: 112px;
  resize: vertical;
  padding: 9px 10px;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: 12px;
  line-height: 1.55;
  font-family: var(--mono);
  display: block;
}

.terminal-empty {
  padding: 12px;
  border-radius: 9px;
  border: 1px dashed var(--border-primary);
  color: var(--text-secondary);
  font-size: 11.5px;
  text-align: center;
}

.console-output {
  background: var(--bg-primary);
  border: 1px solid var(--border-primary);
  border-radius: 10px;
  padding: 9px 11px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.console-output-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.console-pre {
  margin: 0;
  padding: 9px 10px;
  border-radius: 8px;
  background: var(--bg-tertiary);
  color: var(--text-primary);
  font-size: 11.5px;
  line-height: 1.5;
  font-family: var(--mono);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 300px;
  overflow-y: auto;
}

.output-images {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.output-img {
  max-width: 100%;
  max-height: 280px;
  border-radius: 8px;
  border: 1px solid var(--border-primary);
}

/* Onboarding */
.onboarding-hero {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}

.onboarding-icon .brand-logo {
  width: 40px;
  height: 40px;
}

.feature-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 7px;
}

@media (max-width: 420px) {
  .feature-grid {
    grid-template-columns: 1fr;
  }
}

.feature-chip {
  background: var(--bg-primary);
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  padding: 8px 9px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 11px;
  color: var(--text-secondary);
}

.feature-chip strong {
  color: var(--text-primary);
  font-size: 11.5px;
}

.auth-steps, .auth-url-box {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.auth-row {
  display: flex;
  gap: 7px;
  flex-wrap: wrap;
  align-items: center;
}

.url-readonly {
  font-size: 11px;
  color: var(--text-secondary);
}

.muted { color: var(--text-secondary); margin: 3px 0 0; }
.small { font-size: 12px; }

/* Toasts & Errors */
.inline-error {
  background: var(--danger-bg);
  color: var(--danger);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12px;
}

.toast {
  border-radius: 9px;
  padding: 8px 11px;
  font-size: 12px;
  font-weight: 550;
}
.toast-success { background: var(--ok-bg); color: var(--ok); }
.toast-error { background: var(--danger-bg); color: var(--danger); }
.toast-info { background: var(--bg-tertiary); color: var(--text-primary); }

/* Settings Drawer & Update Indicator */
.btn-icon-rel {
  position: relative;
}

.btn-settings-active {
  border-color: var(--accent-strong);
  color: var(--accent-strong);
}

.update-dot {
  position: absolute;
  top: 2px;
  right: 2px;
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: var(--accent-strong);
  box-shadow: 0 0 0 2px var(--bg-primary);
}

.settings-card {
  gap: 12px;
}

.settings-group {
  background: var(--bg-primary);
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  padding: 10px 11px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.settings-group-title {
  font-size: 12px;
  font-weight: 650;
  color: var(--text-primary);
}

.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

@media (max-width: 380px) {
  .settings-grid {
    grid-template-columns: 1fr;
  }
}

.settings-danger-group {
  border-color: rgba(197, 34, 31, 0.25);
}

/* Bottom-Right Floating Update Notification Popup */
.update-popup {
  position: fixed;
  right: 12px;
  bottom: 12px;
  z-index: 60;
  width: min(318px, calc(100vw - 24px));
  background: var(--bg-secondary);
  border: 1px solid var(--accent-strong);
  border-left: 3.5px solid var(--accent-strong);
  border-radius: 11px;
  padding: 10px 12px;
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.28);
  display: flex;
  flex-direction: column;
  gap: 7px;
  animation: popupSlideIn 0.22s ease-out;
}

@keyframes popupSlideIn {
  from { opacity: 0; transform: translateY(10px); }
  to { opacity: 1; transform: translateY(0); }
}

.update-popup-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.update-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  font-weight: 700;
  color: var(--accent-strong);
}

.update-ver {
  font-size: 12px;
  color: var(--text-primary);
}

.update-popup-body {
  font-size: 11.5px;
  color: var(--text-secondary);
  line-height: 1.45;
}

.update-popup-body code {
  font-family: var(--mono);
  font-size: 11px;
  color: var(--text-primary);
}

.update-popup-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
`;

const html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Colab Monitor</title>
  <style>${css}</style>
</head>
<body>
  <div id="app"></div>
  <script type="module">${jsCode}</script>
</body>
</html>
`;

writeFileSync(resolve(outDir, "dashboard.html"), html, "utf-8");
console.log(`Built ${resolve(outDir, "dashboard.html")} (${html.length} bytes)`);
