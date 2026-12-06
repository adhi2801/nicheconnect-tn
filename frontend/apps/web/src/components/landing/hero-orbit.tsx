"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { frameAt, frameSrc, nearestArrived, progressThrough, stillSuffices, widthFor, ORBIT_FRAMES } from "@/lib/orbit";

// The temple turns as the reader scrolls (frontend.md 8b). The first frame is a plain image the server sends, so the
// page paints and reads without any script; only after it has painted, and only for people who have not asked for
// less motion, the other frames load in the background and a canvas takes over. No animation library: a public page
// ships almost no JavaScript (frontend.md section 4).
export function HeroOrbit({ alt, children }: { alt: string; children: ReactNode }) {
  const stage = useRef<HTMLElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const node = stage.current;
    const paint = canvas.current;
    const context = paint?.getContext("2d");
    if (!node || !paint || !context) return;
    // Motion can be reduced at any time, not only before the page opened: the turn stops at once and the still
    // shows, and it starts again if motion is allowed again (frontend.md 8b and section 6).
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let end: (() => void) | undefined;
    const follow = () => {
      if (motion.matches) {
        end?.();
        end = undefined;
        delete paint.dataset.ready;
      } else if (!end) {
        end = turn(node, paint, context);
      }
    };
    follow();
    motion.addEventListener("change", follow);
    return () => {
      motion.removeEventListener("change", follow);
      end?.();
    };
  }, []);

  return (
    <section ref={stage} className="landing-stage relative h-[260svh]" aria-labelledby="landing-title">
      <div className="sticky top-0 h-svh overflow-hidden">
        {/* The still: the page's largest paint, and all a reader without script or with reduced motion sees. */}
        {/* eslint-disable-next-line @next/next/no-img-element -- pre-sized WebP from export_landing.py; no optimiser to run */}
        <img
          src={frameSrc(0, 1280)}
          srcSet={`${frameSrc(0, 640)} 640w, ${frameSrc(0, 960)} 960w, ${frameSrc(0, 1280)} 1280w`}
          sizes="100vw"
          width={1280}
          height={720}
          alt={alt}
          fetchPriority="high"
          decoding="async"
          className="absolute inset-0 h-full w-full object-cover lg:translate-x-[16%]"
        />
        <canvas ref={canvas} aria-hidden className="landing-orbit absolute inset-0 h-full w-full lg:translate-x-[16%]" />
        <div className="landing-veil absolute inset-0" aria-hidden />
        <div className="relative mx-auto flex h-full max-w-6xl flex-col justify-end px-6 pb-16 sm:pb-24">{children}</div>
      </div>
    </section>
  );
}

/** Turns the temple on the canvas as the reader scrolls, until the returned function is called. */
function turn(node: HTMLElement, paint: HTMLCanvasElement, context: CanvasRenderingContext2D): () => void {
  const width = widthFor(window.innerWidth, window.devicePixelRatio);
  const frames: (HTMLImageElement | undefined)[] = new Array(ORBIT_FRAMES);
  let shown = -1;
  let queued = 0;
  let stopped = false;

  const draw = () => {
    queued = 0;
    const box = node.getBoundingClientRect();
    const wanted = frameAt(progressThrough(box.top, box.height, window.innerHeight));
    if (stillSuffices(wanted, shown)) return;
    // The nearest frame that has arrived, so a slow connection shows the turn coarsely rather than not at all.
    const index = nearestArrived(wanted, (frame) => frames[frame] !== undefined);
    const image = index < 0 ? undefined : frames[index];
    if (!image || index === shown) return;
    shown = index;
    const ratio = Math.max(paint.width / image.naturalWidth, paint.height / image.naturalHeight);
    const w = image.naturalWidth * ratio;
    const h = image.naturalHeight * ratio;
    context.drawImage(image, (paint.width - w) / 2, (paint.height - h) / 2, w, h);
    paint.dataset.ready = "true";
  };
  const request = () => {
    if (!queued) queued = requestAnimationFrame(draw);
  };
  const size = () => {
    const density = Math.min(2, window.devicePixelRatio || 1);
    paint.width = Math.round(paint.clientWidth * density);
    paint.height = Math.round(paint.clientHeight * density);
    shown = -1;
    request();
  };

  const load = () => {
    // Nearest the start first: the reader meets those frames first.
    for (let index = 0; index < ORBIT_FRAMES; index += 1) {
      // A frame is decoded when it is first drawn, so only frames the reader scrolls through are ever held decoded.
      const image = new Image();
      image.decoding = "async";
      image.onload = () => {
        if (stopped) return;
        frames[index] = image;
        request();
      };
      image.src = frameSrc(index, width);
    }
  };
  // Older Safari has no requestIdleCallback, so both are optional here; the cast only says so to the type checker.
  const scope = window as Window & { requestIdleCallback?: (fn: () => void) => number; cancelIdleCallback?: (handle: number) => void };
  let pending: (() => void) | undefined;
  const start = () => {
    if (scope.requestIdleCallback) {
      const handle = scope.requestIdleCallback(load);
      pending = () => scope.cancelIdleCallback?.(handle);
    } else {
      const handle = window.setTimeout(load, 200);
      pending = () => window.clearTimeout(handle);
    }
  };
  if (document.readyState === "complete") start();
  else window.addEventListener("load", start, { once: true });

  size();
  window.addEventListener("scroll", request, { passive: true });
  window.addEventListener("resize", size);
  return () => {
    stopped = true;
    pending?.();
    cancelAnimationFrame(queued);
    window.removeEventListener("scroll", request);
    window.removeEventListener("resize", size);
    window.removeEventListener("load", start);
  };
}
