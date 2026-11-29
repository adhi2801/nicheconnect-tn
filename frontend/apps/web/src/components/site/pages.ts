// The public pages that exist (frontend/design/website-plan.md section 2). The header and footer link only to these, so a visitor never
// follows a link to "not found". A page is added here in the same change that builds it.
export const BUILT_PAGES: ReadonlySet<string> = new Set<string>([]);
export const isBuilt = (href: string): boolean => BUILT_PAGES.has(href);
