/* One small icon set, drawn for this world: 16px grid, 1.6 stroke, round joins. */

const PATHS: Record<string, string> = {
  data: "M3 4.2c0-1.2 2.2-2.2 5-2.2s5 1 5 2.2-2.2 2.2-5 2.2-5-1-5-2.2Zm0 0v7.6c0 1.2 2.2 2.2 5 2.2s5-1 5-2.2V4.2M3 8c0 1.2 2.2 2.2 5 2.2s5-1 5-2.2",
  wait: "M4 2h8M4 14h8M5 2c0 3.2 6 3.6 6 6s-6 2.8-6 6M11 2c0 3.2-6 3.6-6 6s6 2.8 6 6",
  doc: "M4 2h5.5L12.5 5v9H4V2Zm5.5 0v3h3M6.2 8h4M6.2 10.6h4",
  mail: "M2 4h12v8.5H2V4Zm0 .4 6 4.6 6-4.6",
  memory: "M5.2 2.5h5.6v11L8 11.4l-2.8 2.1v-11Z",
  talk: "M2.5 3.5h11v7H8l-3 2.6v-2.6H2.5v-7Z",
  case: "M2.5 5.5h11v7.5h-11V5.5Zm3.2 0V3.4h4.6v2.1M2.5 8.8h11",
  manage: "M3 13.5V9.2M8 13.5V2.8M13 13.5V6.4",
  search: "M7 2.6a4.4 4.4 0 1 1 0 8.8 4.4 4.4 0 0 1 0-8.8Zm3.3 7.7 3.2 3.2",
  tool: "M9.6 2.6a3.3 3.3 0 0 0-3 4.7l-4 4 1.9 1.9 4-4a3.3 3.3 0 0 0 4.7-3L11 8.4 9.4 8 9 6.4l2.1-2.2a3.3 3.3 0 0 0-1.5-1.6Z",
  back: "M9.8 3.5 5.3 8l4.5 4.5",
  close: "M3.5 3.5l9 9m0-9-9 9",
  play: "M4.5 3v10l8.5-5-8.5-5Z",
  pause: "M4.5 3v10M11.5 3v10",
  replay: "M3 8a5 5 0 1 0 1.6-3.7M3 2.6v2.6h2.7M8 5.4V8l1.9 1.3",
  send: "M2.5 8 13.5 3 10 13.5 7.6 9.2 2.5 8Zm5.1 1.2L13.5 3",
  frame: "M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10",
  link: "M6.5 3.5h-3v9h9v-3M9 2.5h4.5V7M13.5 2.5 7.5 8.5",
  alert: "M8 2.2 14 13H2L8 2.2Zm0 4.3v3.2m0 1.9v.1",
  decide: "M8 2.5v4M8 6.5 3.5 10v3.5M8 6.5l4.5 3.5v3.5M2 13.5h3M11 13.5h3",
  stop: "M5.5 2h5L14 5.5v5L10.5 14h-5L2 10.5v-5L5.5 2Zm-1 6h7",
  check: "M3 8.5 6.5 12 13 4.5",
  folder: "M2 4h4.5l1.5 1.5h6V13H2V4Z",
  inbox: "M2 9.5 4 3h8l2 6.5V13H2V9.5Zm0 0h3.5L6.5 11h3l1-1.5H14",
  person: "M8 2.5a2.6 2.6 0 1 1 0 5.2 2.6 2.6 0 0 1 0-5.2ZM3 13.5c.6-2.6 2.6-4 5-4s4.4 1.4 5 4",
};

export type IconName = keyof typeof PATHS;

export function iconSvg(name: string, size = 14): string {
  const d = PATHS[name] || PATHS.tool;
  return `<svg width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
}
