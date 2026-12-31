export const soundscapes = {
  rain: "Gentle rain",
  ocean: "Ocean waves",
  forest: "Forest breeze",
};

// Keep decoded audio only for the lifetime of the practice dialog.
export function createAmbience() {
  let context, master, current, request;
  const buffers = new Map();

  function setVolume(value) {
    master?.gain.setTargetAtTime(value / 100, context.currentTime, 0.04);
  }

  function fadeOut(seconds) {
    if (!current) return;
    const { source, fade } = current;
    const now = context.currentTime;
    fade.gain.setTargetAtTime(0, now, seconds / 5);
    source.stop(now + seconds);
    current = null;
  }

  function stop(seconds = 0.08) {
    request?.abort();
    fadeOut(seconds);
  }

  async function play(name, volume, offset, onError) {
    request?.abort();
    if (!name) return fadeOut(0.6);
    request = new AbortController();
    const { signal } = request;
    const started = performance.now();
    try {
      if (!context) {
        context = new AudioContext();
        master = context.createGain();
        master.connect(context.destination);
      }
      setVolume(volume);
      await context.resume();
      if (signal.aborted) return;
      if (!buffers.has(name)) {
        const response = await fetch("/audio/ambient/" + name + ".mp3", { signal });
        if (!response.ok) throw new Error("Missing ambience");
        const buffer = await context.decodeAudioData(await response.arrayBuffer());
        if (signal.aborted) return;
        buffers.set(name, buffer);
      }
      const source = context.createBufferSource();
      source.buffer = buffers.get(name);
      source.loop = true;
      const fade = context.createGain();
      source.connect(fade);
      fade.connect(master);
      const now = context.currentTime;
      fade.gain.setValueAtTime(0, now);
      fade.gain.setTargetAtTime(1, now, 0.4);
      source.start(now, ((offset + performance.now() - started) / 1000) % source.buffer.duration);
      fadeOut(2);
      current = { source, fade };
    } catch {
      if (!signal.aborted) {
        stop();
        onError();
      }
    }
  }

  function dispose() {
    stop();
    buffers.clear();
    context?.close().catch(() => {});
    context = master = null;
  }

  return { play, setVolume, stop, dispose };
}
