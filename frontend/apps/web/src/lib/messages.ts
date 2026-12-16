import en from "@/messages/en.json";

// Every string a person reads lives in a message catalogue, never in a component (docs/standards/frontend.md section 7).
// English only (D-054); keys are checked by the compiler, so a typo cannot ship. This is the catalogue of the screens the browser
// runs; the landing page's copy has its own (landing-messages.ts), read only on the server, so no screen downloads it (D-219).
export type Paths<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${P}${K}` : Paths<T[K], `${P}${K}.`>;
}[keyof T & string];

/** A `t` for one catalogue: the text at a dotted key, with `{name}` filled from `vars`; an unknown key reads as itself. */
export function translator<Dict extends object>(dict: Dict) {
  return (key: Paths<Dict> & string, vars: Record<string, string | number> = {}): string => {
    const found = key.split(".").reduce<unknown>((node: unknown, part: string) => (node as Record<string, unknown> | undefined)?.[part], dict);
    const text = typeof found === "string" ? found : key;
    return text.replace(/\{(\w+)\}/g, (whole, name: string) => (name in vars ? String(vars[name]) : whole));
  };
}

export type MessageKey = Paths<typeof en>;
export const t = translator(en);
