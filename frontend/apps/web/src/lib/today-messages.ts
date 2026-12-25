import words from "@/messages/today.en.json";
import { translator } from "./messages";

// Today's words, apart from the app's catalogue, so the landing and sign-in never download them (as brand-deals-messages.ts
// and shell-messages.ts). PP1's few new words here took the landing 39 bytes over its JavaScript line in CI (D-249).
export const tToday = translator(words);
