import test from "node:test";
import assert from "node:assert/strict";
import { makePhases, techniques } from "./breathing.js";
import { createCuePlayer, scheduleCues } from "./breathingAudio.js";

const box = makePhases(techniques[1].pattern);

// Record the Web Audio commands without requiring speakers or a browser.
class RecordingContext {
  currentTime = 10;
  tones = [];
  createGain() {
    return {
      connect() {},
      gain: {
        setValueAtTime() {},
        linearRampToValueAtTime() {},
        exponentialRampToValueAtTime() {},
        setTargetAtTime(value) { this.value = value; },
      },
    };
  }
  createOscillator() {
    const tone = {
      connect() {},
      frequency: {
        setValueAtTime(value) { tone.from = value; },
        linearRampToValueAtTime(value) { tone.to = value; },
      },
      start(time) { tone.startAt = time; },
      stop(time) { tone.endAt = time; },
    };
    this.tones.push(tone);
    return tone;
  }
}

test("box breathing schedules rising, hold, falling and hold cues before one final bell", () => {
  const ctx = new RecordingContext();
  const bell = scheduleCues(ctx, ctx.createGain(), box, 2, 0);
  assert.deepEqual(ctx.tones.map(t => t.startAt), [10,14,18,22,26,30,34,38,42,42]);
  assert.equal(ctx.tones[0].endAt, 14);
  assert.ok(ctx.tones[0].from < ctx.tones[0].to);
  assert.ok(ctx.tones[1].endAt < 15);
  assert.ok(ctx.tones[2].from > ctx.tones[2].to);
  assert.equal(bell.endAt, 44);
});

test("resume at the midpoint of an exhale and skip elapsed hold sounds", () => {
  const ctx = new RecordingContext();
  scheduleCues(ctx, ctx.createGain(), box, 1, 10000);
  assert.deepEqual(ctx.tones[0].from, 275);
  assert.equal(ctx.tones[0].endAt, 12);
  const hold = new RecordingContext();
  scheduleCues(hold, hold.createGain(), box, 1, 6000);
  assert.equal(hold.tones[0].startAt, 12);
});

test("skip holds shortens the audio timeline for every preset", () => {
  for (const {pattern} of techniques) {
    const ctx = new RecordingContext();
    scheduleCues(ctx, ctx.createGain(), makePhases(pattern, true), 1, 0);
    const end = 10 + pattern[0] + pattern[2];
    assert.deepEqual(ctx.tones.map(t => t.startAt), [10, 10 + pattern[0], end, end]);
  }
});

test("stop cancels pending playback and an unavailable context reports failure", async () => {
  const previous = globalThis.AudioContext;
  let active;
  let failed = false;
  const player = createCuePlayer();
  try {
    globalThis.AudioContext = class extends RecordingContext {
      constructor() { super(); active = this; }
      async resume() {}
      async close() { this.state = "closed"; }
    };
    const play = () => player.play(box, 1, 0, 40, () => {}, () => { failed = true; });
    const pending = play();
    player.stop();
    await pending;
    assert.equal(active.state, "closed");
    assert.equal(active.tones.length, 0);
    assert.equal(failed, false);
    await play();
    assert.equal(active.tones.length, 6);
    active.tones.at(-1).onended();
    assert.equal(active.state, "closed");
    globalThis.AudioContext = undefined;
    await play();
    assert.equal(failed, true);
  } finally {
    if (previous === undefined) delete globalThis.AudioContext;
    else globalThis.AudioContext = previous;
  }
});
