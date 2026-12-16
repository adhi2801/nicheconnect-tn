import landing from "@/messages/landing.en.json";
import { translator, type Paths } from "./messages";

// The landing page's copy, apart from the app's catalogue: the landing renders on the server and ships no words to the
// browser, while every screen that runs in the browser downloads messages/en.json. Kept apart, the sign-in page (and the
// landing, which prefetches it) no longer carries the landing's words (D-219). Import it only from server components.
export type LandingKey = Paths<typeof landing>;
export const tLanding = translator(landing);
