import { useEffect, useRef, useState } from "react";
import { API_BASE_URL } from "../config";
import { csrfFetch } from "../utils/authFetch";
import { normalizeSettings, readSettings, writeSettings } from "../utils/breathingPreferences";

const endpoint = API_BASE_URL + "/preferences/me/breathing";
// Serialize writes across quick navigation away from and back to Breathe.
const writes = new Map();

export function useBreathingSettings(userId) {
  const key = "still_breathing_v1_" + (userId ?? "guest");
  const [initial] = useState(() => readSettings(key));
  const [settings, setSettings] = useState(initial.settings);
  const [loading, setLoading] = useState(Boolean(userId) && !initial.pending);
  const [notice, setNotice] = useState("");
  const latest = useRef(initial.settings);
  const edited = useRef(false);
  const timer = useRef(null);

  function flush() {
    if (!timer.current) return;
    clearTimeout(timer.current);
    timer.current = null;
    const snapshot = latest.current;
    const task = (writes.get(key) ?? Promise.resolve()).then(async () => {
      try {
        const response = await csrfFetch(endpoint + "?account_id=" + userId, {
          method: "PUT", keepalive: true,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(snapshot),
        });
        if (!response.ok) throw new Error();
        if (latest.current !== snapshot) return;
        const cached = readSettings(key);
        if (JSON.stringify(cached.settings) === JSON.stringify(snapshot)) {
          writeSettings(key, snapshot, false);
        }
        setNotice("");
      } catch {
        if (latest.current === snapshot) setNotice("Account sync failed. Reopen Breathe to retry.");
      }
    });
    writes.set(key, task);
    task.finally(() => {
      if (writes.get(key) === task) writes.delete(key);
    });
  }

  function update(patch) {
    edited.current = true;
    const next = { ...latest.current, ...patch };
    latest.current = next;
    setSettings(next);
    const stored = writeSettings(key, next, Boolean(userId));
    if (!userId) {
      setNotice(stored ? "" : "Browser storage unavailable. Settings will last until you leave.");
      return;
    }
    clearTimeout(timer.current);
    timer.current = setTimeout(flush, 400);
  }

  useEffect(() => {
    if (!userId) return;
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      await writes.get(key);
      if (signal.aborted || edited.current) return;
      const cached = readSettings(key);
      if (cached.pending) {
        update(cached.settings);
        return;
      }
      try {
        const response = await fetch(endpoint, { credentials: "include", signal });
        if (!response.ok) throw new Error();
        const remote = normalizeSettings(await response.json());
        if (signal.aborted || edited.current) return;
        latest.current = remote;
        setSettings(remote);
        writeSettings(key, remote, false);
        setNotice("");
      } catch {
        if (!signal.aborted && !edited.current) setNotice("Couldn’t load account settings.");
      }
    }
    function retry() {
      if (edited.current && readSettings(key).pending) {
        update({});
        flush();
      }
    }
    window.addEventListener("online", retry);
    window.addEventListener("pagehide", flush);
    const timeout = setTimeout(() => {
      controller.abort();
      setLoading(false);
      setNotice("Couldn’t load account settings.");
    }, 5000);
    load().finally(() => {
      clearTimeout(timeout);
      if (!signal.aborted) setLoading(false);
    });
    return () => {
      clearTimeout(timeout);
      controller.abort();
      window.removeEventListener("online", retry);
      window.removeEventListener("pagehide", flush);
      flush();
    };
  }, [key, userId]);

  return { settings, update, notice };
}
