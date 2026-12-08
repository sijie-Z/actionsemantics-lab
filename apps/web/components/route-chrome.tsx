"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";

import { documentTitle, routeTitle } from "@/lib/routes";

/**
 * Client-side route chrome: the document title (React hoists the rendered
 * <title> into the head), a skip link, a polite route announcement, and focus
 * movement to the main landmark after a client-side navigation. The first
 * render only establishes the title so the initial load does not steal focus
 * or announce itself.
 */
export function RouteChrome() {
  const pathname = usePathname() || "/";
  const title = routeTitle(pathname);
  const [announcement, setAnnouncement] = useState("");
  const initial = useRef(true);

  useEffect(() => {
    if (initial.current) {
      initial.current = false;
      return;
    }
    setAnnouncement(`${title} page loaded`);
    const frame = window.requestAnimationFrame(() => {
      document.getElementById("main-content")?.focus();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [pathname, title]);

  return (
    <>
      <title>{documentTitle(pathname)}</title>
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>
    </>
  );
}
