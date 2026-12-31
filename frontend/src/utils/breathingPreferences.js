import { techniques } from "./breathing.js";
import { soundscapes } from "./ambience.js";
import { cueStyles } from "./breathingAudio.js";

export const durations = [1, 2, 3, 5, 10, 15, 20, 30, 45, 60];
export const defaults = Object.freeze({
  technique: null, minutes: 5, enabled: false, style: "bowl",
  volume: 40, scene: "", level: 35, skip: false,
});

export function normalizeSettings(input) {
  const settings = { ...defaults };
  if (!input) return settings;
  if (techniques.some(t => t.name === input.technique)) settings.technique = input.technique;
  if (durations.includes(input.minutes)) settings.minutes = input.minutes;
  if (Object.hasOwn(cueStyles, input.style)) settings.style = input.style;
  if (Object.hasOwn(soundscapes, input.scene)) settings.scene = input.scene;
  for (const key of ["enabled", "skip"]) {
    if (typeof input[key] === "boolean") settings[key] = input[key];
  }
  for (const key of ["level", "volume"]) {
    const n = input[key];
    if (Number.isInteger(n) && n >= 0 && n <= 100) settings[key] = n;
  }
  return settings;
}

export function readSettings(key) {
  try {
    const data = JSON.parse(localStorage.getItem(key));
    return { settings: normalizeSettings(data?.settings), pending: data?.pending === true };
  } catch {
    return { settings: defaults, pending: false };
  }
}

export function writeSettings(key, settings, pending) {
  try {
    localStorage.setItem(key, JSON.stringify({ settings, pending }));
    return true;
  } catch {
    return false;
  }
}
