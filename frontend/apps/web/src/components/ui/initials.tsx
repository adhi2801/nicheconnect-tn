import { initials } from "@/lib/format";

/** The initials in a warm circle; decorative, since the name is always written beside it. */
export function Initials({ name, size }: { name: string | null; size: number }) {
  return (
    <span aria-hidden style={{ width: size, height: size, fontSize: size * 0.325 }} className="grid shrink-0 place-items-center rounded-full bg-sunk font-semibold leading-none text-ink">
      {/* A handle reads as words: "lakshmi.loves" is LL. */}
      {name ? initials(name.replace(/[._-]+/g, " ")) : null}
    </span>
  );
}
