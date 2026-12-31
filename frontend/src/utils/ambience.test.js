import test from "node:test";
import assert from "node:assert/strict";
import { createAmbience } from "./ambience.js";

function setup(t) {
  const original = globalThis.AudioContext;
  const sources = [];
  const gains = [];
  globalThis.AudioContext = class {
    currentTime = 10;
    async resume() {}
    async close() {}
    async decodeAudioData() { return { duration: 31 }; }
    createGain() {
      const gain = {
        setTargetAtTime(value) { this.value = value; },
        setValueAtTime(value) { this.value = value; },
      };
      gains.push(gain);
      return { gain, connect() {} };
    }
    createBufferSource() {
      const source = {
        connect() {},
        start(time, offset) { this.offset = offset; },
        stop(time) { this.stopAt = time; },
      };
      sources.push(source);
      return source;
    }
  };
  const player = createAmbience();
  t.after(() => {
    player.dispose();
    if (original) globalThis.AudioContext = original;
    else delete globalThis.AudioContext;
  });
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response("audio"));
  return { player, sources, gains, fetch };
}

test("ambience loops from elapsed time, changes volume and crossfades cached tracks", async t => {
  const { player, sources, gains, fetch } = setup(t);
  await player.play("rain", 35, 33000, assert.fail);
  assert.equal(sources[0].loop, true);
  assert.ok(sources[0].offset >= 2 && sources[0].offset < 3);
  player.setVolume(60);
  assert.equal(gains[0].value, 0.6);
  await player.play("forest", 60, 0, assert.fail);
  assert.equal(sources[0].stopAt, 12);
  await player.play("rain", 60, 0, assert.fail);
  assert.equal(fetch.mock.callCount(), 2);
  player.stop();
  assert.equal(sources[2].stopAt, 10.08);
});

test("a pending track cannot start after pause", async t => {
  const { player, sources, fetch } = setup(t);
  let resolve;
  fetch.mock.mockImplementation(() => new Promise(done => { resolve = done; }));
  const pending = player.play("ocean", 35, 0, assert.fail);
  await Promise.resolve();
  player.stop();
  resolve(new Response("audio"));
  await pending;
  assert.equal(sources.length, 0);
});

test("missing audio reports the error without starting playback", async t => {
  const { player, sources, fetch } = setup(t);
  fetch.mock.mockImplementation(async () => new Response(null, { status: 404 }));
  let failed = false;
  await player.play("forest", 35, 0, () => { failed = true; });
  assert.equal(failed, true);
  assert.equal(sources.length, 0);
});
