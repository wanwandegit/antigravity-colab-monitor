import type { HardwareSpecRef } from "./types.js";

export const FALLBACK_CATALOG: Record<string, HardwareSpecRef> = {
  CPU: {
    vram: "无 GPU",
    ram_standard: "~12.7 GB",
    ram_high_mem: "~51 GB",
    supports_high_mem: true,
    note: "轻量脚本、数据清洗与调试",
  },
  T4: {
    vram: "15 GB",
    ram_standard: "~12.7 GB",
    ram_high_mem: "~51 GB",
    supports_high_mem: true,
    note: "入门 GPU · 推理与中小模型",
  },
  L4: {
    vram: "22.5 GB",
    ram_standard: "~53 GB",
    ram_high_mem: null,
    supports_high_mem: false,
    note: "高性价比 GPU · 固定高内存规格",
  },
  G4: {
    vram: "96 GB (RTX PRO 6000)",
    ram_standard: "固定高内存",
    ram_high_mem: null,
    supports_high_mem: false,
    note: "新一代工作站级 GPU · 固定单一规格",
  },
  A100: {
    vram: "40 / 80 GB",
    ram_standard: "~83.5 GB",
    ram_high_mem: "~167 GB",
    supports_high_mem: true,
    note: "旗舰训练 GPU · 大模型微调",
  },
  H100: {
    vram: "80 GB",
    ram_standard: "~167 GB",
    ram_high_mem: null,
    supports_high_mem: false,
    note: "超大规模训练与推理 · 固定高内存规格",
  },
  V5E1: {
    vram: "16 GB HBM",
    ram_standard: "~47 GB",
    ram_high_mem: null,
    supports_high_mem: false,
    note: "TPU v5e-1 · JAX / PyTorch XLA",
  },
  V6E1: {
    vram: "32 GB HBM",
    ram_standard: "~170 GB",
    ram_high_mem: null,
    supports_high_mem: false,
    note: "TPU v6e-1 · 高带宽矩阵加速",
  },
};

export const ICONS = {
  logo: `<svg class="brand-logo" viewBox="0 0 128 128" fill="none" aria-hidden="true">
    <rect x="12" y="12" width="104" height="104" rx="26" fill="#F9AB00" fill-opacity="0.16" stroke="#E37400" stroke-width="6"/>
    <path d="M46 50C38.268 50 32 56.268 32 64C32 71.732 38.268 78 46 78C51.6 78 56.4 74.7 58.6 69.9" stroke="#E37400" stroke-width="9" stroke-linecap="round"/>
    <path d="M82 50C89.732 50 96 56.268 96 64C96 71.732 89.732 78 82 78C76.4 78 71.6 74.7 69.4 69.9" stroke="#F9AB00" stroke-width="9" stroke-linecap="round"/>
    <path d="M54 64H74" stroke="#E37400" stroke-width="7.5" stroke-linecap="round"/>
  </svg>`,
  refresh: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.7"/><path d="M13.5 2.5v2.8h-2.8"/></svg>`,
  bolt: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9.2 1.8 3.6 9h4.1l-.9 5.2L12.4 7H8.3l.9-5.2Z"/></svg>`,
  server: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="2.5" width="12" height="4.5" rx="1.2"/><rect x="2" y="9" width="12" height="4.5" rx="1.2"/><circle cx="4.5" cy="4.75" r="0.6" fill="currentColor"/><circle cx="4.5" cy="11.25" r="0.6" fill="currentColor"/></svg>`,
  terminal: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="1.8" y="2.5" width="12.4" height="11" rx="2"/><path d="m4.8 6 2.2 2-2.2 2"/><path d="M8.5 10h2.7"/></svg>`,
  play: `<svg class="ico" viewBox="0 0 16 16" fill="currentColor"><path d="M4.5 3.3c0-.7.76-1.14 1.37-.78l7.02 4.18c.59.35.59 1.21 0 1.56l-7.02 4.18c-.61.36-1.37-.08-1.37-.78V3.3Z"/></svg>`,
  plus: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M8 3.2v9.6M3.2 8h9.6"/></svg>`,
  copy: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 5.5V3.7A1.2 1.2 0 0 0 9.3 2.5H3.7A1.2 1.2 0 0 0 2.5 3.7v5.6a1.2 1.2 0 0 0 1.2 1.2h1.8"/></svg>`,
  check: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m3.5 8.5 3 3 6-6.5"/></svg>`,
  external: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 3.5H3.8A1.3 1.3 0 0 0 2.5 4.8v7.4a1.3 1.3 0 0 0 1.3 1.3h7.4a1.3 1.3 0 0 0 1.3-1.3V9.5"/><path d="M9.5 2.5h4v4"/><path d="M13.5 2.5 7.5 8.5"/></svg>`,
  calendar: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="2.2" y="3.2" width="11.6" height="10.6" rx="1.8"/><path d="M5.2 1.8v2.6M10.8 1.8v2.6M2.2 6.8h11.6"/></svg>`,
  stop: `<svg class="ico-sm" viewBox="0 0 16 16" fill="currentColor"><rect x="3.5" y="3.5" width="9" height="9" rx="1.8"/></svg>`,
  chip: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="4.2" y="4.2" width="7.6" height="7.6" rx="1.4"/><path d="M6.2 1.8v2.4M9.8 1.8v2.4M6.2 11.8v2.4M9.8 11.8v2.4M1.8 6.2h2.4M1.8 9.8h2.4M11.8 6.2h2.4M11.8 9.8h2.4"/></svg>`,
  sliders: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2.5 4.5h11M2.5 11.5h11"/><circle cx="6" cy="4.5" r="1.5" fill="var(--bg-primary)"/><circle cx="10.5" cy="11.5" r="1.5" fill="var(--bg-primary)"/></svg>`,
  gear: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="8" r="2.2"/><path d="M13.2 9.6a1.1 1.1 0 0 0 .22 1.21l.04.04a1.33 1.33 0 1 1-1.88 1.88l-.04-.04a1.1 1.1 0 0 0-1.21-.22 1.1 1.1 0 0 0-.67 1.01v.12a1.33 1.33 0 1 1-2.66 0v-.06a1.1 1.1 0 0 0-.72-1.01 1.1 1.1 0 0 0-1.21.22l-.04.04a1.33 1.33 0 1 1-1.88-1.88l.04-.04a1.1 1.1 0 0 0 .22-1.21 1.1 1.1 0 0 0-1.01-.67h-.12a1.33 1.33 0 1 1 0-2.66h.06a1.1 1.1 0 0 0 1.01-.72 1.1 1.1 0 0 0-.22-1.21l-.04-.04a1.33 1.33 0 1 1 1.88-1.88l.04.04a1.1 1.1 0 0 0 1.21.22h.05a1.1 1.1 0 0 0 .67-1.01v-.12a1.33 1.33 0 1 1 2.66 0v.06a1.1 1.1 0 0 0 .67 1.01 1.1 1.1 0 0 0 1.21-.22l.04-.04a1.33 1.33 0 1 1 1.88 1.88l-.04.04a1.1 1.1 0 0 0-.22 1.21v.05a1.1 1.1 0 0 0 1.01.67h.12a1.33 1.33 0 1 1 0 2.66h-.06a1.1 1.1 0 0 0-1.01.67Z"/></svg>`,
  sparkle: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v2.4M8 11.6V14M2 8h2.4M11.6 8H14M4 4l1.6 1.6M10.4 10.4 12 12M12 4l-1.6 1.6M5.6 10.4 4 12"/></svg>`,
  close: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg>`,
  alert: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.2 14 13H2L8 2.2Z"/><path d="M8 6.2v3.2"/><circle cx="8" cy="11.4" r="0.6" fill="currentColor"/></svg>`,
  folder: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 4.2A1.4 1.4 0 0 1 3.4 2.8h3l1.4 1.6h4.8A1.4 1.4 0 0 1 14 5.8v6a1.4 1.4 0 0 1-1.4 1.4H3.4A1.4 1.4 0 0 1 2 11.8v-7.6Z"/></svg>`,
  file: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 2.2h5.2L12.5 5.5v8.3H4V2.2Z"/><path d="M9.2 2.2v3.3h3.3"/></svg>`,
  trash: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4.5h10M6 4.5V3h4v1.5M4.5 4.5l.7 8.5h5.6l.7-8.5"/></svg>`,
  history: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 8a5.5 5.5 0 1 0 1.4-3.7"/><path d="M2.5 2.5v2.8h2.8"/><path d="M8 5.2V8l2 1.2"/></svg>`,
  upload: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 10.8V3.2M5.2 6 8 3.2 10.8 6"/><path d="M2.8 11.2v1.6A1.2 1.2 0 0 0 4 14h8a1.2 1.2 0 0 0 1.2-1.2v-1.6"/></svg>`,
  download: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.8v7.6M5.2 7.6 8 10.4l2.8-2.8"/><path d="M2.8 11.2v1.6A1.2 1.2 0 0 0 4 14h8a1.2 1.2 0 0 0 1.2-1.2v-1.6"/></svg>`,
  user: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="5.2" r="2.6"/><path d="M3 13.4c.7-2.4 2.6-3.7 5-3.7s4.3 1.3 5 3.7"/></svg>`,
  chevronDown: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="m4.5 6.3 3.5 3.4 3.5-3.4"/></svg>`,
  drive: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"><path d="M5.6 2.5h4.8l3.6 6.3-2.4 4.2H4.4L2 8.8l3.6-6.3Z"/><path d="M5.6 2.5 9.2 8.8M2 8.8h12"/></svg>`,
};
