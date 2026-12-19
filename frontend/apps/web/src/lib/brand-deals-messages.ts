import words from "@/messages/brand-deals.en.json";
import { translator, type Paths } from "./messages";

// Brand: Deals' words, apart from the app's catalogue. Every screen that runs in the browser downloads messages/en.json,
// and the sign-in page (which the landing prefetches) is one of them, so a screen's own words kept there would make the
// landing and sign-in heavier with every screen built. Kept here, they ship only with the Deals page (as D-219 did for
// the landing's copy). Words shared across screens (common.*, deals.card.*) stay in en.json.
export type BrandDealsKey = Paths<typeof words>;
export const tb = translator(words);
