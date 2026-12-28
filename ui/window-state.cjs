// Pure window geometry helpers for the Electron shell. Kept dependency-free so
// clamping and persistence can be tested with plain Node.
const fs = require("node:fs");
const path = require("node:path");

const DEFAULT_BOUNDS = { width: 1160, height: 760 };
const MIN_BOUNDS = { width: 860, height: 610 };

function isFiniteNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}

function intersection(a, b) {
  const width = Math.max(0, Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x));
  const height = Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));
  return width * height;
}

function validDisplays(displays) {
  if (!Array.isArray(displays)) return [];
  return displays.filter((display) => {
    const area = display && display.workArea;
    return area && isFiniteNumber(area.x) && isFiniteNumber(area.y)
      && isFiniteNumber(area.width) && area.width > 0
      && isFiniteNumber(area.height) && area.height > 0;
  }).map((display) => ({
    workArea: {
      x: Math.round(display.workArea.x),
      y: Math.round(display.workArea.y),
      width: Math.round(display.workArea.width),
      height: Math.round(display.workArea.height),
    },
  }));
}

function nearestDisplay(bounds, displays) {
  // Prefer the display showing the most of the saved window. If it was on a
  // monitor that is no longer connected, fall back to the nearest remaining one.
  const cx = bounds.x + bounds.width / 2;
  const cy = bounds.y + bounds.height / 2;
  let best = displays[0];
  let bestArea = -1;
  let bestDistance = Number.POSITIVE_INFINITY;
  for (const display of displays) {
    const area = display.workArea;
    const overlap = intersection(bounds, area);
    const dx = cx - (area.x + area.width / 2);
    const dy = cy - (area.y + area.height / 2);
    const distance = dx * dx + dy * dy;
    if (overlap > bestArea || (overlap === bestArea && distance < bestDistance)) {
      best = display;
      bestArea = overlap;
      bestDistance = distance;
    }
  }
  return best;
}

function normalizeWindowState(saved, displays, defaults = {}) {
  const fallbackWidth = isFiniteNumber(defaults.width) && defaults.width > 0
    ? Math.round(defaults.width) : DEFAULT_BOUNDS.width;
  const fallbackHeight = isFiniteNumber(defaults.height) && defaults.height > 0
    ? Math.round(defaults.height) : DEFAULT_BOUNDS.height;
  const minWidth = isFiniteNumber(defaults.minWidth) ? defaults.minWidth : MIN_BOUNDS.width;
  const minHeight = isFiniteNumber(defaults.minHeight) ? defaults.minHeight : MIN_BOUNDS.height;
  let width = isFiniteNumber(saved && saved.width) && saved.width > 0 ? Math.round(saved.width) : fallbackWidth;
  let height = isFiniteNumber(saved && saved.height) && saved.height > 0 ? Math.round(saved.height) : fallbackHeight;
  const maximized = Boolean(saved && saved.maximized === true);
  const list = validDisplays(displays);
  if (!list.length) {
    return {
      x: isFiniteNumber(saved && saved.x) ? Math.round(saved.x) : null,
      y: isFiniteNumber(saved && saved.y) ? Math.round(saved.y) : null,
      width: Math.max(minWidth, width),
      height: Math.max(minHeight, height),
      maximized,
    };
  }
  const hasPosition = isFiniteNumber(saved && saved.x) && isFiniteNumber(saved && saved.y);
  // The first display is expected to be the primary display.
  const primary = list[0].workArea;
  const probe = {
    x: hasPosition ? Math.round(saved.x) : Math.round(primary.x + (primary.width - width) / 2),
    y: hasPosition ? Math.round(saved.y) : Math.round(primary.y + (primary.height - height) / 2),
    width,
    height,
  };
  const area = hasPosition ? nearestDisplay(probe, list).workArea : primary;
  width = Math.min(Math.max(width, minWidth), Math.max(320, area.width));
  height = Math.min(Math.max(height, minHeight), Math.max(240, area.height));
  let x;
  let y;
  if (hasPosition) {
    x = Math.min(Math.max(probe.x, area.x), area.x + Math.max(0, area.width - width));
    y = Math.min(Math.max(probe.y, area.y), area.y + Math.max(0, area.height - height));
  } else {
    x = Math.round(area.x + Math.max(0, area.width - width) / 2);
    y = Math.round(area.y + Math.max(0, area.height - height) / 2);
  }
  return { x, y, width, height, maximized };
}

function loadWindowState(file, displays, defaults = {}) {
  let saved = null;
  try {
    saved = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    saved = null;
  }
  return normalizeWindowState(saved && typeof saved === "object" ? saved : null, displays, defaults);
}

function saveWindowState(file, state) {
  const folder = path.dirname(file);
  fs.mkdirSync(folder, { recursive: true });
  const temporary = `${file}.${process.pid}.tmp`;
  const data = JSON.stringify({
    x: isFiniteNumber(state.x) ? Math.round(state.x) : null,
    y: isFiniteNumber(state.y) ? Math.round(state.y) : null,
    width: Math.round(state.width),
    height: Math.round(state.height),
    maximized: Boolean(state.maximized),
  }, null, 2);
  let fd;
  try {
    fd = fs.openSync(temporary, "w");
    fs.writeFileSync(fd, data, "utf8");
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = undefined;
    fs.renameSync(temporary, file);
  } catch (error) {
    if (fd !== undefined) {
      try { fs.closeSync(fd); } catch { /* ignore */ }
    }
    try { fs.unlinkSync(temporary); } catch { /* ignore */ }
    throw error;
  }
}

function captureWindowState(browserWindow) {
  const maximized = Boolean(browserWindow.isMaximized && browserWindow.isMaximized());
  let bounds;
  try {
    bounds = browserWindow.getNormalBounds ? browserWindow.getNormalBounds() : browserWindow.getBounds();
  } catch {
    bounds = browserWindow.getBounds();
  }
  return {
    x: Math.round(bounds.x),
    y: Math.round(bounds.y),
    width: Math.round(bounds.width),
    height: Math.round(bounds.height),
    maximized,
  };
}

module.exports = {
  DEFAULT_BOUNDS,
  MIN_BOUNDS,
  normalizeWindowState,
  loadWindowState,
  saveWindowState,
  captureWindowState,
};
