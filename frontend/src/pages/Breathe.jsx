import { useEffect, useRef, useState } from "react";
import { usePlayer } from "../context/PlayerContext";
import { cycleLength, getCue, makePhases, techniques } from "../utils/breathing";
import "./Breathe.css";

function clock(seconds) {
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function Practice({ technique, close }) {
  const dialog = useRef(null);
  const { pausePlayback } = usePlayer();
  const [cycles, setCycles] = useState(5);
  const [skip, setSkip] = useState(false);
  const [status, setStatus] = useState("ready");
  const [elapsed, setElapsed] = useState(0);
  const origin = useRef(0);
  const phases = makePhases(technique.pattern, skip);
  const total = cycleLength(phases) * cycles;
  const cue = getCue(phases, cycles, elapsed);
  const ready = status === "ready";
  const running = status === "running";

  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);

  function start(offset = 0) {
    pausePlayback();
    origin.current = performance.now() - offset;
    setElapsed(offset);
    setStatus("running");
  }

  function pause() {
    setElapsed(performance.now() - origin.current);
    setStatus("paused");
  }

  useEffect(() => {
    if (!running || cue.done) return;
    let frame;
    function tick() {
      const ms = performance.now() - origin.current;
      setElapsed(ms);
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

  return (
    <dialog ref={dialog} className="practice" aria-labelledby="practice-name" onCancel={close}>
      <p className="eyebrow">Breathing practice</p>
      <h2 id="practice-name">{technique.name}</h2>
      {ready ? (
        <>
          <p>{technique.description}</p>
          <div className="practice-pattern">
            {phases.map(p => <span key={p.index}>{p.label}<strong>{p.seconds}s</strong></span>)}
          </div>
          {technique.pattern[1] > 0 && (
            <label><input type="checkbox" checked={skip} onChange={e => setSkip(e.target.checked)} /> Skip holds</label>
          )}
          <div className="practice-actions">
            <label>Cycles <select value={cycles} onChange={e => setCycles(Number(e.target.value))}>
              {[1, 3, 5, 10, 15, 20].map(n => <option key={n}>{n}</option>)}
            </select></label>
            <span>{clock(total)} total</span>
          </div>
          <p>Follow a comfortable pace. Stop and breathe normally if you feel uncomfortable.</p>
          <div className="practice-actions">
            <button onClick={close}>Back</button>
            <button className="button button--primary" onClick={() => start()}>Start practice</button>
          </div>
        </>
      ) : cue.done ? (
        <>
          <h3 role="status">Practice complete</h3>
          <p>{cycles} {cycles === 1 ? "cycle" : "cycles"} · {clock(total)}</p>
          <p>This practice isn’t saved to Progress yet.</p>
          <div className="practice-actions">
            <button onClick={() => start()}>Repeat</button>
            <button className="button button--primary" onClick={close}>Done</button>
          </div>
        </>
      ) : (
        <>
          <div className="practice-orb">
            <div aria-hidden="true" style={{ transform: "scale(" + (0.64 + cue.expansion * 0.36) + ")" }} />
            <strong role="status">{running ? cue.phase.label : "Paused"}</strong>
            <span>{cue.remaining}</span>
          </div>
          <p>Cycle {cue.completed + 1} of {cycles} · {clock(total - Math.floor(elapsed / 1000))} left</p>
          <div className="practice-actions">
            <button onClick={() => start()}>Restart</button>
            <button className="button button--primary" onClick={running ? pause : () => start(elapsed)}>
              {running ? "Pause" : "Resume"}
            </button>
            <button onClick={close}>Stop</button>
          </div>
        </>
      )}
    </dialog>
  );
}

export default function Breathe() {
  const [selected, setSelected] = useState(null);
  return (
    <main className="breathe site-shell">
      <p className="eyebrow">Guided breathing</p>
      <h1>Find your rhythm</h1>
      <p>Choose a pattern, set your cycles and follow the circle.</p>
      <div className="breathing-grid">
        {techniques.map(({ name, pattern, description }, i) => (
          <button key={name} onClick={() => setSelected(techniques[i])} aria-haspopup="dialog">
            <svg viewBox="-50 -50 100 100" aria-hidden="true">
              {Array.from({ length: 6 + i * 2 }, (_, j) => (
                <ellipse key={j} rx="22" ry="42" transform={"rotate(" + j * 180 / (6 + i * 2) + ")"} />
              ))}
            </svg>
            <strong>{name}</strong>
            <span>{description}</span>
            <small>{pattern.filter(Boolean).join(" · ")} seconds <b aria-hidden="true">→</b></small>
          </button>
        ))}
      </div>
      {selected && <Practice technique={selected} close={() => setSelected(null)} />}
    </main>
  );
}
