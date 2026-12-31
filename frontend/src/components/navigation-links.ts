// hrefs are static; labels resolve through the `nav` namespace at
// render time so the language switcher updates the menu live.
export const NAV_LINKS = [
  { href: "/", key: "home" },
  { href: "/races", key: "races" },
  { href: "/live", key: "live" },
  { href: "/standings", key: "standings" },
  { href: "/drivers", key: "drivers" },
  { href: "/teams", key: "teams" },
  { href: "/cars", key: "cars" },
  { href: "/rules", key: "rules" },
  { href: "/circuits", key: "circuits" },
  { href: "/stats", key: "stats" },
] as const;

export function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname.startsWith(href);
}
