// Web Audio time is in seconds. The practice timer passes milliseconds.
export function scheduleCues(context, output, phases, cycles, elapsedMs) {
  const now = context.currentTime;
  let cursor = -elapsedMs / 1000;

  function tone(from, to, length, peak) {
    const end = cursor + length;
    if (end <= 0) return; // Don't repeat cues that ended before resume.

    const startAt = now + Math.max(0, cursor);
    const endAt = now + end;
    const remaining = endAt - startAt;
    const oscillator = context.createOscillator();
    const envelope = context.createGain();
    oscillator.connect(envelope);
    envelope.connect(output);

    // Resume partway through a pitch slide at the corresponding frequency.
    const fraction = Math.max(0, -cursor / length);
    oscillator.frequency.setValueAtTime(from + (to - from) * fraction, startAt);
    oscillator.frequency.linearRampToValueAtTime(to, endAt);

    // A short fade at either edge avoids clicks. Bells decay after the strike.
    const attack = Math.min(from === to ? 0.025 : 0.16, remaining / 3);
    envelope.gain.setValueAtTime(0, startAt);
    envelope.gain.linearRampToValueAtTime(peak, startAt + attack);
    if (from === to) {
      envelope.gain.exponentialRampToValueAtTime(0.0001, endAt);
    } else {
      envelope.gain.setValueAtTime(peak, endAt - remaining * 0.6);
      envelope.gain.linearRampToValueAtTime(0, endAt);
    }
    oscillator.start(startAt);
    oscillator.stop(endAt);
    return oscillator;
  }

  for (let cycle = 0; cycle < cycles; cycle++) {
    for (const { label, seconds } of phases) {
      if (label === "Inhale") tone(290, 340, Math.min(seconds, 1.2), 0.048);
      if (label === "Exhale") tone(290, 235, Math.min(seconds, 1.4), 0.048);
      if (label === "Hold") tone(495, 495, Math.min(seconds, 0.85), 0.04);
      cursor += seconds;
    }
  }
  // Two simultaneous frequencies give the final bell a fuller sound.
  tone(886, 886, 1.1, 0.012);
  return tone(440, 440, 2, 0.055);
}

export const cueStyles = {
  bowl: "Tibetan bowl",
  bamboo: "Bamboo tap",
  synth: "Soft tones",
};

export function scheduleSamples(context, output, phases, cycles, elapsedMs, buffer) {
  const now = context.currentTime;
  let cursor = -elapsedMs / 1000;

  function strike(rate, level, limit) {
    // Preserve the attack on initial load, but never replay a past phase.
    if (cursor < -0.25) return;
    const start = now + Math.max(0, cursor);
    const length = Math.min(buffer.duration / rate, limit + Math.min(0, cursor));
    if (length <= 0) return;
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.playbackRate.value = rate;
    const envelope = context.createGain();
    source.connect(envelope);
    envelope.connect(output);
    envelope.gain.setValueAtTime(level, start);
    envelope.gain.setValueAtTime(level, start + length * 0.35);
    envelope.gain.linearRampToValueAtTime(0, start + length);
    source.start(start);
    source.stop(start + length);
    return source;
  }

  for (let cycle = 0; cycle < cycles; cycle++) {
    for (const { label, seconds } of phases) {
      if (label === "Inhale") strike(1.05, 1, Math.min(seconds, 1.8));
      if (label === "Exhale") strike(0.78, 1, Math.min(seconds, 2.2));
      if (label === "Hold") strike(0.92, 0.55, Math.min(seconds, 0.5));
      cursor += seconds;
    }
  }
  // A double strike distinguishes completion even for a short bamboo tap.
  strike(1, 0.8, 0.5);
  cursor += 0.55;
  return strike(0.87, 1, 3);
}

export function createCuePlayer() {
  const samples = new Map();
  let context;
  let volumeNode;

  function stop() {
    const previous = context;
    context = volumeNode = null;
    if (previous && previous.state !== "closed") {
      previous.close().catch(() => {});
    }
  }

  function setVolume(percent) {
    if (volumeNode) {
      volumeNode.gain.setTargetAtTime(percent / 100, context.currentTime, 0.015);
    }
  }

  // Call directly from a click so the browser can authorize sound.
  async function play(phases, cycles, elapsedMs, volume, onEnd, onError, style = "synth", preview = false) {
    stop();
    let active;
    try {
      active = new AudioContext();
      context = active;
      const requested = performance.now();
      await active.resume();
      if (active !== context) return;
      volumeNode = active.createGain();
      volumeNode.gain.value = volume / 100;
      volumeNode.connect(active.destination);
      if (style !== "synth" && !samples.has(style)) {
        const response = await fetch("/audio/cues/" + style + ".wav");
        if (!response.ok) throw new Error("Missing cue sample");
        const decoded = await active.decodeAudioData(await response.arrayBuffer());
        if (active !== context) return;
        samples.set(style, decoded);
      }
      const elapsed = preview ? 0 : elapsedMs + (performance.now() - requested);
      const bell = style === "synth"
        ? scheduleCues(active, volumeNode, phases, cycles, elapsed)
        : scheduleSamples(active, volumeNode, phases, cycles, elapsed, samples.get(style));
      function finish() {
        if (active !== context) return;
        stop();
        onEnd();
      }
      if (bell) bell.onended = finish;
      else finish();
    } catch {
      if (active && active !== context) return;
      stop();
      onError();
    }
  }

  return { play, stop, setVolume };
}
