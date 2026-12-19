import words from "@/messages/shell.en.json";
import { translator, type Paths } from "./messages";

// The signed-in frame's words (sidebar, top bar, tabs, footer), apart from the app's catalogue: the sign-in page, which
// the landing prefetches, never shows the frame, so these ship only with the signed-in screens (as D-219 did for the
// landing's copy, and brand-deals-messages.ts for Brand: Deals).
export type ShellKey = Paths<typeof words>;
export const tShell = translator(words);
