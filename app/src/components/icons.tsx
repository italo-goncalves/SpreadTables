// Small stroke icons (24px grid, drawn for 16px display).
const P = (d: string) => (props: { className?: string }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" {...props}>
    {d.split("|").map((x, i) => (
      <path key={i} d={x} />
    ))}
  </svg>
);

export const I = {
  undo: P("M9 14 4 9l5-5|M4 9h11a5 5 0 0 1 0 10h-3"),
  redo: P("m15 14 5-5-5-5|M20 9H9a5 5 0 0 0 0 10h3"),
  open: P("M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"),
  save: P("M5 3h11l3 3v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z|M7 3v5h8V3|M7 21v-7h10v7"),
  import: P("M12 3v12|m7 10 5 5 5-5|M4 19h16"),
  export: P("M12 15V3|m7 8 5-5 5 5|M4 19h16"),
  table: P("M4 5h16v14H4z|M4 10h16|M10 10v9"),
  plus: P("M12 5v14|M5 12h14"),
  calc: P("M6 3h12v18H6z|M9 7h6|M9 12h.01|M12 12h.01|M15 12h.01|M9 16h.01|M12 16h.01|M15 16h.01"),
  plot: P("M4 20V4|M4 20h16|M8 16l4-5 3 3 5-7"),
  pivot: P("M4 4h6v6H4z|M14 14h6v6h-6z|M14 7h3a3 3 0 0 1 3 3v1|m18 9 2 2 2-2|M10 17H7a3 3 0 0 1-3-3v-1|m6 15-2-2-2 2"),
  more: P("M5 12h.01|M12 12h.01|M19 12h.01"),
  sort: P("M7 4v16|m4 8 3-4 3 4|M17 20V4|m14 16 3 4 3-4"),
  filter: P("M4 5h16l-6 7v6l-4 2v-8z"),
  close: P("M6 6l12 12|M18 6 6 18"),
  sun: P("M12 4V2|M12 22v-2|M4 12H2|M22 12h-2|m5.6 5.6-1.4-1.4|m19.8 19.8-1.4-1.4|m5.6 18.4-1.4 1.4|M19.8 4.2l-1.4 1.4|M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"),
  moon: P("M20 14A8 8 0 0 1 10 4a8 8 0 1 0 10 10z"),
  code: P("m8 8-4 4 4 4|m16 8 4 4-4 4|m14 5-4 14"),
  search: P("M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z|m20 20-4-4"),
  stats: P("M5 20v-6|M10 20V8|M15 20v-9|M20 20V4"),
  snow: P("M12 2v20|M4.9 7l14.2 10|M4.9 17 19.1 7"),
  unlink: P("M9 15 6 18a3 3 0 0 1-4-4l3-3|M15 9l3-3a3 3 0 0 1 4 4l-3 3|M8 4v2|M4 8h2|M16 20v-2|M20 16h-2"),
  fx: P("M10 4H8a2 2 0 0 0-2 2v12a2 2 0 0 1-2 2|M4 11h6|m13 9 6 8|m19 9-6 8"),
  trash: P("M4 7h16|M10 11v6|M14 11v6|M6 7l1 13h10l1-13|M9 7V4h6v3"),
  console: P("M4 5h16v14H4z|m8 10 2 2-2 2|M13 14h3"),
  dup: P("M8 8h12v12H8z|M4 16V4h12"),
  brush: P("M14 4l6 6-9 9H5v-6z|M12 6l6 6"),
};
