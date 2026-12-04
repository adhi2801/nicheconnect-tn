import { test } from "node:test";
import assert from "node:assert/strict";
import { ORBIT_FRAMES, frameAt, frameSrc, nearestArrived, progressThrough, stillSuffices, widthFor } from "./orbit.ts";

test("the first frame at the top of the stage and the last at its end, never outside the set", () => {
  assert.equal(frameAt(0), 0);
  assert.equal(frameAt(1), ORBIT_FRAMES - 1);
  assert.equal(frameAt(0.5), Math.round(0.5 * (ORBIT_FRAMES - 1)));
  assert.equal(frameAt(-3), 0);
  assert.equal(frameAt(7), ORBIT_FRAMES - 1);
  assert.equal(frameAt(Number.NaN), 0);
  assert.equal(frameAt(0.5, 0), 0);
});

test("every frame is reached once, in order, as the reader scrolls down", () => {
  const seen = new Set<number>();
  let last = -1;
  for (let step = 0; step <= 1000; step += 1) {
    const frame = frameAt(step / 1000);
    assert.ok(frame >= last, `frame ${frame} after ${last}`);
    last = frame;
    seen.add(frame);
  }
  assert.equal(seen.size, ORBIT_FRAMES);
});

test("progress runs from the stage's top reaching the viewport's top to its end leaving the viewport", () => {
  assert.equal(progressThrough(0, 3000, 1000), 0);
  assert.equal(progressThrough(-1000, 3000, 1000), 0.5);
  assert.equal(progressThrough(-2000, 3000, 1000), 1);
  assert.equal(progressThrough(-9000, 3000, 1000), 1);
  assert.equal(progressThrough(400, 3000, 1000), 0);
  assert.equal(progressThrough(-100, 800, 1000), 0, "a stage shorter than the screen does not scrub");
});

test("each screen loads the smallest frames that are not soft on it", () => {
  assert.equal(widthFor(320, 2), 640, "320 points at 2x is 640 pixels");
  assert.equal(widthFor(390, 2), 960, "390 points at 2x is 780 pixels: 640 would be soft");
  assert.equal(widthFor(390, 3), 960, "past 2x the extra density is not paid for");
  assert.equal(widthFor(360, 1), 640);
  assert.equal(widthFor(1440, 1), 1280);
  assert.equal(widthFor(2560, 2), 1280, "nothing larger exists");
  assert.equal(widthFor(400, 0), 640, "a density of zero counts as one");
});

test("the canvas stays out of the way while the still already shows the wanted frame", () => {
  assert.equal(stillSuffices(0, -1), true, "at the top, before any paint: the still is the first frame");
  assert.equal(stillSuffices(1, -1), false, "scrolled one frame in: the canvas must take over");
  assert.equal(stillSuffices(ORBIT_FRAMES - 1, -1), false);
  assert.equal(stillSuffices(0, 5), false, "back at the top after painting: the canvas covers the still, so it paints the first frame");
  assert.equal(stillSuffices(0, 0), false, "already painted: the caller's own check skips a repeat");
});

test("a slow connection shows the nearest frame that has arrived, never one from the far end of the journey", () => {
  const only = (...frames: number[]) => (frame: number) => frames.includes(frame);
  assert.equal(nearestArrived(10, only(10, 11, 9)), 10, "the wanted frame when it is there");
  assert.equal(nearestArrived(10, only(9, 11)), 9, "one step either side, the earlier first");
  assert.equal(nearestArrived(10, only(11, 30)), 11);
  assert.equal(nearestArrived(10, only(7, 14)), 7, "three steps back beats four forward");
  assert.equal(nearestArrived(10, only(13, 6)), 13, "three forward beats four back");
  assert.equal(nearestArrived(0, only(2, ORBIT_FRAMES - 1)), 2, "no wrap from the start to the end");
  assert.equal(nearestArrived(ORBIT_FRAMES - 1, only(0, ORBIT_FRAMES - 4)), ORBIT_FRAMES - 4, "no wrap from the end to the start");
  assert.equal(nearestArrived(0, only(ORBIT_FRAMES - 1)), ORBIT_FRAMES - 1, "the only frame there is, however far");
  assert.equal(nearestArrived(5, only()), -1, "nothing has arrived");
  assert.equal(nearestArrived(0, only(0, 1)), 0, "the first frame itself, when the reader is back at the top");
  assert.equal(nearestArrived(3, only(0)), 0, "the first frame as the nearest");
  assert.equal(nearestArrived(ORBIT_FRAMES - 1, only(ORBIT_FRAMES - 1)), ORBIT_FRAMES - 1, "the last frame itself");
  assert.equal(nearestArrived(-4, only(0, 5)), 0, "below the set counts as the first frame");
  assert.equal(nearestArrived(ORBIT_FRAMES + 9, only(ORBIT_FRAMES - 1, 0)), ORBIT_FRAMES - 1, "past the set counts as the last");
  assert.equal(nearestArrived(0, only(0), 0), -1, "an empty set has no frame");
});

test("the nearest arrived frame, checked against every wanted frame and many sets of arrived ones", () => {
  // Each set is drawn from a fixed seed, so a failure always repeats.
  let seed = 20261205;
  const next = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  for (let round = 0; round < 300; round += 1) {
    const share = next();
    const set = new Set(Array.from({ length: ORBIT_FRAMES }, (_, frame) => frame).filter(() => next() < share));
    for (let wanted = 0; wanted < ORBIT_FRAMES; wanted += 1) {
      const found = nearestArrived(wanted, (frame) => set.has(frame));
      if (set.size === 0) {
        assert.equal(found, -1);
        continue;
      }
      assert.ok(set.has(found), `round ${round}: ${found} has not arrived`);
      const best = Math.min(...[...set].map((frame) => Math.abs(frame - wanted)));
      assert.equal(Math.abs(found - wanted), best, `round ${round}, wanted ${wanted}: ${found} is not the nearest`);
      if (set.has(wanted - best)) assert.equal(found, wanted - best, `round ${round}, wanted ${wanted}: a tie goes to the earlier frame`);
    }
  }
});

test("frame paths are two-digit and per width", () => {
  assert.equal(frameSrc(0, 640), "/landing/orbit/640/f00.webp");
  assert.equal(frameSrc(47, 1280), "/landing/orbit/1280/f47.webp");
});
