import test from "node:test";
import assert from "node:assert/strict";
import { defaults, normalizeSettings, readSettings, writeSettings } from "./breathingPreferences.js";

test("restores sound, muted levels, duration and technique separately for each profile", t => {
  const data = new Map();
  globalThis.localStorage = { setItem: data.set.bind(data), getItem: data.get.bind(data) };
  t.after(() => { delete globalThis.localStorage; });
  const chosen = { ...defaults, minutes: 60, level: 0, enabled: true, style: "bamboo",
    technique: "Box breathing", volume: 15, scene: "rain", skip: true };
  writeSettings("guest", { ...defaults, minutes: 15 }, false);
  writeSettings("user1", chosen, true);
  assert.deepEqual(readSettings("user1"), { settings: chosen, pending: true });
  assert.equal(readSettings("guest").settings.minutes, 15);
  assert.deepEqual(readSettings("user2").settings, defaults);
  writeSettings("user1", defaults, false);
  assert.deepEqual(readSettings("user1"), { settings: defaults, pending: false });
  data.set("user1", "{");
  assert.deepEqual(readSettings("user1").settings, defaults);
});

test("invalid stored choices fall back independently", () => {
  assert.deepEqual(normalizeSettings({ minutes: 20, style: "missing", scene: "constructor",
    level: -2, volume: 101, skip: "true", enabled: 1, technique: "unknown" }),
    { ...defaults, minutes: 20 });
});
