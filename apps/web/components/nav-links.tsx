"use client";

import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Workspace" },
  { href: "/runs", label: "Runs" },
  { href: "/matrix", label: "Matrix" },
  { href: "/faults", label: "Faults" },
  { href: "/demo", label: "Demo" },
  { href: "/login", label: "Login" },
];

/**
 * Primary navigation with `aria-current="page"` on the active section. The
 * workspace home is exact-match; section links also cover their detail routes
 * (run detail, demo datasets).
 */
export function NavLinks() {
  const pathname = usePathname() || "/";
  return (
    <>
      {LINKS.map(({ href, label }) => {
        const active =
          href === "/"
            ? pathname === "/"
            : pathname === href || pathname.startsWith(`${href}/`);
        return (
          <a key={href} href={href} aria-current={active ? "page" : undefined}>
            {label}
          </a>
        );
      })}
    </>
  );
}
