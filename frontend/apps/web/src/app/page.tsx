import { HeroOrbit } from "@/components/landing/hero-orbit";
import { Closing, HeroText, Money, Product, Record, SiteHeader, Sides, Steps } from "@/components/landing/sections";
import { tLanding } from "@/lib/landing-messages";

// The landing page (D-141): the turning temple, then what a deal is, the product's own board, the record, the money promise, both sides, and the
// way in. Server-rendered and readable with no script; only the hero's turn runs in the browser.
export default function Home() {
  return (
    <main>
      <div className="landing-stage relative">
        <SiteHeader />
        <HeroOrbit alt={tLanding("landing.hero.imageAlt")}>
          <HeroText />
        </HeroOrbit>
      </div>
      <Steps />
      <Product />
      <Record />
      <Money />
      <Sides />
      <Closing />
    </main>
  );
}
