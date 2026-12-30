/**
 * The little that the launch splash needs to move things: tweens on one clock. Ours, and MIT like the rest of Lite, so
 * that everything in the installer is open source.
 */
const motion = (() => {
  const EASES = {
    "power1.inOut": (t) => (t < 0.5 ? 2 * t * t : 1 - 2 * (1 - t) * (1 - t)),
    "power2.out": (t) => 1 - (1 - t) ** 3,
    "back.out": (t) => 1 + 2.6 * (t - 1) ** 3 + 1.6 * (t - 1) ** 2,      // a little past the end, then back
  };
  const playing = new Set();
  let clock = 0;              // seconds, less any time the computer was too busy to draw: nothing jumps ahead
  let last = null;

  function frame(now) {
    const passed = last === null ? 0 : (now - last) / 1000;
    last = now;
    clock += passed > 0.5 ? 0.033 : passed;
    for (const tween of [...playing]) {
      if (clock < tween.start) continue;
      const t = tween.duration ? Math.min(1, (clock - tween.start) / tween.duration) : 1;
      tween.update?.(EASES[tween.ease](t));
      if (t === 1) {
        playing.delete(tween);
        tween.done?.();
      }
    }
    if (playing.size) requestAnimationFrame(frame);
    else last = null;
  }

  /** update(k) is called on every frame with k going from 0 to 1; done() once, at the end. */
  function play({ duration = 0, delay = 0, ease = "power2.out", update, done }) {
    if (!playing.size) requestAnimationFrame(frame);
    playing.add({ start: clock + delay, duration, ease, update, done });
    update?.(0);
  }

  const mix = (from, to, k) => from + (to - from) * k;
  const between = (low, high) => mix(low, high, Math.random());
  const oneOf = (list) => list[Math.floor(Math.random() * list.length)];

  return { play, mix, between, oneOf };
})();
