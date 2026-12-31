import test from "node:test";
import assert from "node:assert/strict";
import { techniques, makePhases, cycleLength, timedPhases, getCue } from "./breathing.js";

test("all patterns finish after the configured number of cycles", () => {
  techniques.forEach(({ pattern }, i) => {
    const phases = makePhases(pattern);
    const ms = [8, 16, 19, 10, 10][i] * 1000;
    assert.equal(cycleLength(phases) * 1000, ms);
    assert.equal(getCue(phases, ms * 5 / 1000, ms * 5 - 1).remaining, 1);
    assert.deepEqual(getCue(phases, ms * 5 / 1000, ms * 5), { done: true, completed: 5 });
  });
});

test("box cues stay aligned across delayed frames and cycle boundaries", () => {
  const phases = makePhases(techniques[1].pattern);
  for (const [ms, label, expansion] of [[2000,"Inhale",0.5], [4000,"Hold",1],
    [8000,"Exhale",1], [10000,"Exhale",0.5], [12000,"Hold",0], [32000,"Inhale",0]]) {
    const cue = getCue(phases, 48, ms);
    assert.equal(cue.phase.label, label);
    assert.equal(cue.expansion, expansion);
    assert.equal(cue.completed, Math.floor(ms / 16000));
  }
});

test("skipping holds preserves the exhale and shortens the cycle", () => {
  const phases = makePhases(techniques[2].pattern, true);
  assert.equal(cycleLength(phases), 12);
  assert.equal(getCue(phases, 12, 4000).phase.label, "Exhale");
  assert.equal(getCue(phases, 12, 8000).expansion, 0.5);
});

test("visual and audio cues end on time even during a partial cycle", () => {
  for (const { pattern } of techniques) {
    const phases = makePhases(pattern);
    for (const seconds of [60, 900, 1200, 3600]) {
      assert.equal(cycleLength(timedPhases(phases, seconds)), seconds);
      assert.equal(getCue(phases, seconds, seconds * 1000 - 1).remaining, 1);
      assert.equal(getCue(phases, seconds, seconds * 1000).done, true);
    }
  }
});
