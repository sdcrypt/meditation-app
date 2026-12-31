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

export function createCuePlayer() {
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
  async function play(phases, cycles, elapsedMs, volume, onEnd, onError) {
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
      const elapsed = elapsedMs + (performance.now() - requested);
      const bell = scheduleCues(active, volumeNode, phases, cycles, elapsed);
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
