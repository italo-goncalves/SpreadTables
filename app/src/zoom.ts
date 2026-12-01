// Board zoom levels and sharp rendering.
//
// The board zooms by scaling its cards with a CSS transform. Text in the DOM is redrawn at
// the new size, but canvases (table grids, plots) are bitmaps drawn at the screen's pixel
// ratio, so a transform above 100% stretches them and they blur. Two fixes:
// - zoom moves between fixed levels, so the canvases are redrawn once per level instead
//   of on every wheel tick;
// - `window.devicePixelRatio` reports the screen's ratio times the zoom (and the interface
//   size), so the grid and Vega draw their canvases at the resolution they are shown at.

export const ZOOM_LEVELS = [0.1, 0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
export const MIN_ZOOM = ZOOM_LEVELS[0];
export const MAX_ZOOM = ZOOM_LEVELS[ZOOM_LEVELS.length - 1];

/** Interface sizes offered in Preferences (whole-app text and layout scale). */
export const UI_SCALES = [0.8, 0.9, 1, 1.1, 1.25, 1.5];

/** Index of the level closest to `z` (on a log scale, so 0.1 and 0.25 split fairly). */
function nearestIndex(z: number): number {
  let best = 0;
  for (let i = 1; i < ZOOM_LEVELS.length; i++) {
    if (Math.abs(Math.log(ZOOM_LEVELS[i] / z)) < Math.abs(Math.log(ZOOM_LEVELS[best] / z))) best = i;
  }
  return best;
}

export function nearestLevel(z: number): number {
  return ZOOM_LEVELS[nearestIndex(z)];
}

/** The next level above (dir 1) or below (dir -1) `z`, clamped to the ends. */
export function stepLevel(z: number, dir: 1 | -1): number {
  const i = nearestIndex(z);
  const cur = ZOOM_LEVELS[i];
  // a zoom between levels goes to the neighbour on the requested side first
  if (dir > 0 && z < cur - 1e-6) return cur;
  if (dir < 0 && z > cur + 1e-6) return cur;
  return ZOOM_LEVELS[Math.min(ZOOM_LEVELS.length - 1, Math.max(0, i + dir))];
}

/** The largest level that is not above `z` (fitting the board must not crop it). */
export function levelAtOrBelow(z: number): number {
  let out = ZOOM_LEVELS[0];
  for (const l of ZOOM_LEVELS) if (l <= z + 1e-6) out = l;
  return out;
}

// ---- pixel ratio ---------------------------------------------------------------------------

let zoomSource: () => number = () => 1;
let uiScale = 1;

/** Where the board's current zoom is read from (the React Flow store). */
export function setZoomSource(f: () => number) {
  zoomSource = f;
}

export function setUiScaleForPixels(s: number) {
  uiScale = s;
}

/** Make `window.devicePixelRatio` include the board zoom and interface size (never lower
 *  than the screen's own ratio: zooming out keeps full resolution). */
export function installPixelRatio() {
  const own = Object.getOwnPropertyDescriptor(window, "devicePixelRatio");
  const proto = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(window), "devicePixelRatio");
  const get = own?.get ?? proto?.get;
  if (!get) return;
  const native = () => get.call(window) as number;
  try {
    Object.defineProperty(window, "devicePixelRatio", {
      configurable: true,
      get: () => native() * Math.max(1, uiScale) * Math.max(1, nearestLevel(zoomSource())),
    });
  } catch {
    /* not redefinable here: canvases stay at the screen's ratio */
  }
}
