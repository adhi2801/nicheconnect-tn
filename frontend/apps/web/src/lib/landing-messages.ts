import landing from "@/messages/landing.en.json";
import { translator } from "./messages";

// The landing page's copy, apart from the app's catalogue: the landing renders on the server and ships no words to the
// browser, while every screen that runs in the browser downloads messages/en.json. Kept apart, the sign-in page (and the
// landing, which prefetches it) no longer carries the landing's words (D-219). Import it only from server components.
type Paths<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${P}${K}` : Paths<T[K], `${P}${K}.`>;
}[keyof T & string];

export type LandingKey = Paths<typeof landing>;
export const tLanding = translator(landing);
