import { useEffect, useRef, useState } from "react";
import { usePlayer } from "../context/PlayerContext";
import { getCue, makePhases, techniques, timedPhases } from "../utils/breathing";
import { API_BASE_URL, DEVICE_ID } from "../config";
import { csrfFetch } from "../utils/authFetch";
import { createCuePlayer, cueStyles } from "../utils/breathingAudio";
import { createAmbience, soundscapes } from "../utils/ambience";
import { useAuth } from "../context/AuthContext";
import { defaults, durations } from "../utils/breathingPreferences";
import { useBreathingSettings } from "./useBreathingSettings";
import "./Breathe.css";

function attemptId() {
  // getRandomValues also works on local network HTTP previews.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
}

function clock(seconds) {
  if (seconds === 3600) return "1:00:00";
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function Practice({ technique, close, settings, update, notice }) {
  const { minutes, scene, level, style, enabled, volume } = settings;
  const skip = technique.name === "4-7-8 breathing" && settings.skip;
  const [ambient] = useState(createAmbience);
  const [sampling, setSampling] = useState(false);
  const [ambientError, setAmbientError] = useState(false);
  const [audio] = useState(createCuePlayer);
  const [previewing, setPreviewing] = useState(false);
  const [audioError, setAudioError] = useState(false);
  const dialog = useRef(null);
  const { pausePlayback } = usePlayer();
  const [status, setStatus] = useState("ready");
  const [elapsed, setElapsed] = useState(0);
  const attempt = useRef(null);
  const [saving, setSaving] = useState("");
  const origin = useRef(0);
  const phases = makePhases(technique.pattern, skip);
  const total = minutes * 60;
  const cue = getCue(phases, total, elapsed);
  const ready = status === "ready";
  const running = status === "running";

  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    function stopHiddenAudio() {
      if (document.hidden) {
        ambient.stop();
        setSampling(false);
        audio.stop();
        setPreviewing(false);
      }
    }
    document.addEventListener("visibilitychange", stopHiddenAudio);
    return () => {
      document.removeEventListener("visibilitychange", stopHiddenAudio);
      audio.stop();
      ambient.dispose();
      element.close();
    };
  }, [audio, ambient]);

  useEffect(() => {
    if (cue.done) ambient.stop(1.5);
  }, [cue.done, ambient]);

  function playScene(name, offset) {
    setAmbientError(false);
    ambient.play(name, level, offset, () => {
      setSampling(false);
      setAmbientError(true);
    });
  }

  function playAudio(offset, preview = false, selected = style) {
    setAudioError(false);
    setPreviewing(preview);
    // Preview one shortened cycle without starting a tracked practice.
    const pattern = preview ? phases.map(p => ({ ...p, seconds: 1 })) : timedPhases(phases, total);
    audio.play(pattern, 1, offset, volume,
      () => setPreviewing(false),
      () => {
        setPreviewing(false);
        setAudioError(true);
      }, selected, preview);
  }

  function toggleSound(checked) {
    update({ enabled: checked });
    if (!checked) {
      audio.stop();
      setPreviewing(false);
    } else if (running) {
      playAudio(performance.now() - origin.current);
    }
  }

  async function save(ms) {
    const current = attempt.current;
    if (!current) return;
    const seconds = Math.min(total, Math.floor(ms / 1000));
    const request = ++current.version;
    current.seconds = seconds;
    setSaving("saving");
    try {
      const response = await csrfFetch(API_BASE_URL + "/sessions/breathing", {
        method: "PUT",
        keepalive: true,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          attempt: current.id, device_id: Number(DEVICE_ID), technique: technique.name,
          duration_sec: total, skip_holds: skip, elapsed_sec: seconds,
        }),
      });
      if (!response.ok) throw new Error("Save failed");
      if (attempt.current === current && request === current.version) setSaving("saved");
    } catch {
      if (attempt.current === current && request === current.version) setSaving("failed");
    }
  }

  function start(offset) {
    if (offset == null) {
      offset = 0;
      if (settings.technique !== technique.name) update({ technique: technique.name });
      if (running && !cue.done) save(performance.now() - origin.current);
      attempt.current = { id: attemptId(), version: 0 };
      save(0);
    }
    pausePlayback();
    origin.current = performance.now() - offset;
    setSampling(false);
    playScene(scene, offset);
    if (enabled) playAudio(offset);
    else audio.stop();
    setElapsed(offset);
    setStatus("running");
  }

  function pause() {
    ambient.stop();
    audio.stop();
    const ms = performance.now() - origin.current;
    setElapsed(ms);
    save(ms);
    setStatus("paused");
  }

  useEffect(() => {
    if (!running || cue.done) return;
    let frame;
    function tick() {
      const ms = performance.now() - origin.current;
      setElapsed(ms);
      if (ms >= total * 1000 || ms >= (attempt.current.seconds + 10) * 1000) save(ms);
      if (ms < total * 1000) frame = requestAnimationFrame(tick);
    }
    function onVisibility() {
      if (document.hidden) {
        cancelAnimationFrame(frame);
        pause();
      }
    }
    frame = requestAnimationFrame(tick);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [running, cue.done, total]);

  function finish() {
    if (running && !cue.done) pause();
    if (ready || cue.done || status === "stopped") close();
    else setStatus("stopped");
  }

  const controls = (
    <div className="practice-sound">
      <div className="practice-ambient">
        <label>Nature
          <select value={scene} onChange={e => {
            const next = e.target.value;
            update({ scene: next });
            setAmbientError(false);
            if (running || sampling) playScene(next, running ? performance.now() - origin.current : 0);
            if (!next) setSampling(false);
          }}>
            <option value="">Off</option>
            {Object.entries(soundscapes).map(([key, label]) =>
              <option key={key} value={key}>{label}</option>
            )}
          </select>
        </label>
        {scene && (
          <label>
            <input type="range" aria-label="Nature volume" value={level}
              onChange={e => {
                const value = Number(e.target.value);
                update({ level: value });
                ambient.setVolume(value);
              }} />
            {level}%
          </label>
        )}
        {ready && scene && (
          <button onClick={() => {
            if (sampling) ambient.stop();
            else {
              pausePlayback();
              playScene(scene, 0);
            }
            setSampling(!sampling);
          }}>{sampling ? "Stop nature preview" : "Preview nature"}</button>
        )}
        {ambientError && <small role="status">Nature audio unavailable. Choose another sound or continue in silence.</small>}
      </div>
      <label>
        <input type="checkbox" checked={enabled} onChange={e => toggleSound(e.target.checked)} />
        {" "}Sound cues
      </label>
      {enabled && (
        <label>Style
          <select value={style} onChange={e => {
            const next = e.target.value;
            update({ style: next });
            if (previewing) playAudio(0, true, next);
            else if (running) playAudio(performance.now() - origin.current, false, next);
          }}>
            {Object.entries(cueStyles).map(([key, label]) =>
              <option key={key} value={key}>{label}</option>
            )}
          </select>
        </label>
      )}
      {enabled && (
        <label>
          <input type="range" aria-label="Cue volume" min="0" max="100" value={volume}
            onChange={e => {
              const value = Number(e.target.value);
              update({ volume: value });
              audio.setVolume(value);
            }} />
          {volume}%
        </label>
      )}
      {ready && enabled && (
        <button onClick={() => {
          if (previewing) {
            audio.stop();
            setPreviewing(false);
          } else {
            pausePlayback();
            playAudio(0, true);
          }
        }}>{previewing ? "Stop preview" : "Preview cues"}</button>
      )}
      {notice && <small role="status">{notice}</small>}
      {audioError && <small role="status">Sound unavailable. You can continue with visual cues.</small>}
    </div>
  );

  const feedback = (
    <div role="status">
      {saving === "saving" && "Saving…"}
      {saving === "saved" && elapsed >= 1000 && "Saved to Progress"}
      {saving === "failed" && <>Couldn’t save practice. <button onClick={() => save(elapsed)}>Retry</button></>}
    </div>
  );

  return (
    <dialog ref={dialog} className="practice" aria-labelledby="practice-name" onCancel={event => { event.preventDefault(); finish(); }}>
      <p className="eyebrow">Breathing practice</p>
      <h2 id="practice-name">{technique.name}</h2>
      {ready ? (
        <>
          <p>{technique.description}</p>
          <div className="practice-pattern">
            {phases.map(p => <span key={p.index}>{p.label}<strong>{p.seconds}s</strong></span>)}
          </div>
          {technique.name === "4-7-8 breathing" && (
            <label><input type="checkbox" checked={skip} onChange={e => { audio.stop(); setPreviewing(false); update({ skip: e.target.checked }); }} /> Skip holds</label>
          )}
          <div className="practice-actions">
            <label>Duration <select value={minutes} onChange={e => update({ minutes: Number(e.target.value) })}>
              {durations.map(n => (
                <option key={n} value={n}>{n === 60 ? "1 hour" : n + " min"}</option>
              ))}
            </select></label>
          </div>
          {controls}
          {enabled && <small>{style === "synth"
            ? "Inhale on the rising tone and exhale on the falling tone. A chime marks each hold."
            : "Inhale on the higher strike and exhale on the lower one. A quieter tap marks a hold. Two strikes end the practice."}</small>}
          <p><button className="practice-reset" onClick={() => {
            audio.stop();
            ambient.stop();
            setSampling(false);
            setPreviewing(false);
            setAmbientError(false);
            setAudioError(false);
            update(defaults);
          }}>Restore breathing defaults</button></p>
          <p>Follow a comfortable pace. Stop and breathe normally if you feel uncomfortable.</p>
          <div className="practice-actions">
            <button onClick={close}>Back</button>
            <button className="button button--primary" onClick={() => start()}>Start practice</button>
          </div>
        </>
      ) : cue.done || status === "stopped" ? (
        <>
          <h3 role="status">{cue.done ? "Practice complete" : "Practice stopped"}</h3>
          <p>Practice time · {clock(Math.min(total, Math.floor(elapsed / 1000)))}</p>
          {feedback}
          <div className="practice-actions">
            <button onClick={() => start()}>Repeat</button>
            <button className="button button--primary" onClick={close}>Done</button>
          </div>
        </>
      ) : (
        <>
          {!running && feedback}
          <div className="practice-orb">
            <div aria-hidden="true" style={{ transform: "scale(" + (0.64 + cue.expansion * 0.36) + ")" }} />
            <strong role="status">{running ? cue.phase.label : "Paused"}</strong>
            <span>{cue.remaining}</span>
          </div>
          <p>{clock(total - Math.floor(elapsed / 1000))}</p>
          <div className="practice-actions">
            <button onClick={() => start()}>Restart</button>
            <button className="button button--primary" onClick={running ? pause : () => start(elapsed)}>
              {running ? "Pause" : "Resume"}
            </button>
            <button onClick={finish}>Stop</button>
          </div>
          {controls}
        </>
      )}
    </dialog>
  );
}

export default function Breathe() {
  const { user, isLoading } = useAuth();
  if (isLoading) return <main className="breathe site-shell" role="status">Loading practice settings…</main>;
  return <Library key={user?.id ?? "guest"} userId={user?.id} />;
}

function Library({ userId }) {
  const { settings, update, notice, loading } = useBreathingSettings(userId);
  const [selected, setSelected] = useState(null);
  return (
    <main className="breathe site-shell">
      <p className="eyebrow">Guided breathing</p>
      <h1>Find your rhythm</h1>
      <p>Choose a pattern and duration, then follow the circle.</p>
      {loading && <p role="status">Loading practice settings…</p>}
      {notice && <p role="status">{notice}</p>}
      <div className="breathing-grid">
        {techniques.map(({ name, pattern, description }, i) => (
          <button key={name} disabled={loading} onClick={() => setSelected(techniques[i])} aria-haspopup="dialog">
            <svg viewBox="-50 -50 100 100" aria-hidden="true">
              {Array.from({ length: 6 + i * 2 }, (_, j) => (
                <ellipse key={j} rx="22" ry="42" transform={"rotate(" + j * 180 / (6 + i * 2) + ")"} />
              ))}
            </svg>
            <strong>{name}</strong>
            {settings.technique === name && (
              <span className="breathing-last">Last used</span>
            )}
            <span>{description}</span>
            <small>{pattern.filter(Boolean).join(" · ")} seconds <b aria-hidden="true">→</b></small>
          </button>
        ))}
      </div>
      {selected && <Practice settings={settings} update={update} notice={notice} technique={selected} close={() => setSelected(null)} />}
    </main>
  );
}
