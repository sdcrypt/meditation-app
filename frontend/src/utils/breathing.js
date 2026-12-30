export const techniques = [
  { name: "Equal breathing", pattern: [4, 0, 4, 0], description: "Match each inhale to the length of your exhale." },
  { name: "Box breathing", pattern: [4, 4, 4, 4], description: "Follow four even beats, pausing after each breath in and out." },
  { name: "4-7-8 breathing", pattern: [4, 7, 8, 0], description: "Pause after breathing in, then release slowly over eight seconds." },
  { name: "Extended exhale", pattern: [4, 0, 6, 0], description: "Give each exhale two extra seconds." },
  { name: "Coherent breathing", pattern: [5, 0, 5, 0], description: "Move continuously through six even breaths per minute." },
];

export function makePhases(pattern, skipHolds = false) {
  return ["Inhale", "Hold", "Exhale", "Hold"]
    .map((label, index) => ({ label, seconds: pattern[index], index }))
    .filter(({ label, seconds }) => seconds && !(skipHolds && label === "Hold"));
}

export function cycleLength(phases) {
  return phases.reduce((sum, phase) => sum + phase.seconds, 0);
}

// Derive every cue from the same clock, even when a frame arrives late.
export function getCue(phases, cycles, elapsedMs) {
  const length = cycleLength(phases) * 1000;
  const completed = Math.floor(elapsedMs / length);
  if (completed >= cycles) return { done: true, completed: cycles };

  let offset = elapsedMs % length;
  for (const phase of phases) {
    const duration = phase.seconds * 1000;
    if (offset < duration) {
      const fraction = offset / duration;
      return {
        completed,
        phase,
        remaining: Math.ceil((duration - offset) / 1000),
        expansion: [fraction, 1, 1 - fraction, 0][phase.index],
      };
    }
    offset -= duration;
  }
}
