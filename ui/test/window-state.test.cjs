const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const {
  normalizeWindowState,
  loadWindowState,
  saveWindowState,
  captureWindowState,
} = require("../window-state.cjs");

const primary = { workArea: { x: 0, y: 0, width: 1920, height: 1040 } };
const secondary = { workArea: { x: 1920, y: 100, width: 1280, height: 900 } };

test("centers a fresh window on the primary display", () => {
  const state = normalizeWindowState(null, [primary, secondary]);
  assert.equal(state.width, 1160);
  assert.equal(state.height, 760);
  assert.equal(state.x, 380);
  assert.equal(state.y, 140);
  assert.equal(state.maximized, false);
});

test("restores a valid position and remembers maximized", () => {
  const state = normalizeWindowState(
    { x: 2100, y: 220, width: 1100, height: 700, maximized: true },
    [primary, secondary],
  );
  assert.deepEqual(state, { x: 2100, y: 220, width: 1100, height: 700, maximized: true });
});

test("clamps an off-screen window back onto the primary display", () => {
  const state = normalizeWindowState(
    { x: -8000, y: -4000, width: 2000, height: 1500 },
    [primary, secondary],
  );
  assert.equal(state.width, 1920);
  assert.equal(state.height, 1040);
  assert.equal(state.x, 0);
  assert.equal(state.y, 0);
});

test("clamps a window that is partially off-screen", () => {
  const state = normalizeWindowState(
    { x: 1800, y: -50, width: 1000, height: 700 },
    [primary, secondary],
  );
  // Mostly on the secondary display, so clamp into its work area.
  assert.equal(state.x, 1920);
  assert.equal(state.y, 100);
  assert.equal(state.width, 1000);
  assert.equal(state.height, 700);
});

test("enforces minimum dimensions when the display allows them", () => {
  const state = normalizeWindowState({ x: 20, y: 20, width: 200, height: 100 }, [primary]);
  assert.equal(state.width, 860);
  assert.equal(state.height, 610);
});

test("round-trips through an atomically replaced file", () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "sumi-window-state-"));
  try {
    const file = path.join(folder, "nested", "window-state.json");
    saveWindowState(file, { x: 11.6, y: 22.2, width: 1024.4, height: 720.5, maximized: true });
    const first = loadWindowState(file, [primary]);
    assert.deepEqual(first, { x: 12, y: 22, width: 1024, height: 721, maximized: true });
    saveWindowState(file, { x: 30, y: 40, width: 900, height: 650, maximized: false });
    assert.deepEqual(loadWindowState(file, [primary]), {
      x: 30, y: 40, width: 900, height: 650, maximized: false,
    });
    const leftovers = fs.readdirSync(path.dirname(file)).filter((name) => name.endsWith(".tmp"));
    assert.deepEqual(leftovers, []);
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
});

test("falls back gracefully when the state file is corrupt", () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "sumi-window-state-"));
  try {
    const file = path.join(folder, "window-state.json");
    fs.writeFileSync(file, "{broken", "utf8");
    const state = loadWindowState(file, [primary]);
    assert.equal(state.width, 1160);
    assert.equal(state.x, 380);
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
});

test("captures normal bounds while maximized", () => {
  const fakeWindow = {
    isMaximized: () => true,
    getNormalBounds: () => ({ x: 10, y: 20, width: 1000, height: 700 }),
    getBounds: () => ({ x: 0, y: 0, width: 1920, height: 1040 }),
  };
  assert.deepEqual(captureWindowState(fakeWindow), {
    x: 10, y: 20, width: 1000, height: 700, maximized: true,
  });
});
