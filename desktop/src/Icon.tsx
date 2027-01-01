const paths = {
  appearance: "M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4m0-12.8L17 7M7 17l-1.4 1.4M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  intelligence: "M8 8h8v8H8zM5 5h14v14H5zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  personality: "M12 3c.9 5 4 8.1 9 9-5 .9-8.1 4-9 9-.9-5-4-8.1-9-9 5-.9 8.1-4 9-9Z",
  mic: "M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0V6Zm-3 5v1a6 6 0 0 0 12 0v-1m-6 7v3m-3 0h6",
  memory: "M4 6c0-4 16-4 16 0s-16 4-16 0Zm0 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0",
  activity: "M3 12h4l3-7 4 14 3-7h4",
  automation: "M13 2 5 13h6l-1 9 9-11h-6l1-9Z",
  permissions: "M12 22s7-3.4 7-9V5l-7-3-7 3v8c0 5.6 7 9 7 9Zm-3-10 2 2 4-4",
  settings: "M4 6h9m4 0h3m-5-2v4M4 12h3m4 0h9m-11-2v4m-5 4h9m4 0h3m-5-2v4",
  leftPanel: "M3 5h18v14H3zM9 5v14",
  rightPanel: "M3 5h18v14H3zM15 5v14",
  focus: "M8 4H4v4m12-4h4v4M4 16v4h4m12-4v4h-4m-6-8h4m-2-2v4",
  close: "m6 6 12 12M18 6 6 18",
  copy: "M8 8h12v12H8zM4 16V4h12",
  expand: "M14 4h6v6m0-6-6 6m-4 10H4v-6m0 6 6-6",
  collapse: "M14 4v6h6m-6 0 6-6M4 14h6v6m0-6-6 6",
  arrow: "M12 20V4m-6 6 6-6 6 6",
  stop: "M7 7h10v10H7z",
  left: "m15 6-6 6 6 6",
  right: "m9 6 6 6-6 6",
  chevron: "m6 9 6 6 6-6",
  terminal: "m5 6 5 6-5 6m8 0h6",
  check: "m5 12 4 4L19 6",
  alert: "M12 3 2.5 20h19L12 3Zm0 6v4m0 3v1",
  globe: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-18 0h18m-9 9c-4-4.5-4-13.5 0-18 4 4.5 4 13.5 0 18Z",
} as const;

export type IconName = keyof typeof paths;
export function Icon({ name, size = 17 }: { name: IconName; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.55" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d={paths[name]} />
  </svg>;
}

export function NovaMark() {
  return <svg className="nova-mark" width="26" height="26" viewBox="0 0 32 32" fill="none" aria-hidden="true" focusable="false">
    <path d="M16 2 29 9v14l-13 7-13-7V9Z" stroke="currentColor" />
    <path d="M7 21 12.5 10l5 12L25 10M5 25l9-3m4-12 9-3" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" />
  </svg>;
}
