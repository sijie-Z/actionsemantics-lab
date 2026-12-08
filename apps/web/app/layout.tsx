import type { Metadata } from "next";

import "./globals.css";

import { LogoutButton } from "@/components/logout-button";
import { RouteChrome } from "@/components/route-chrome";

export const metadata: Metadata = {
  description:
    "MCP stateful-write lifecycle and commit-boundary testing workbench",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>
        <RouteChrome />
        <header className="topbar">
          <a className="brand" href="/">
            <span className="brand-mark">AS</span>
            <span>ActionSemantics Lab</span>
          </a>
          <nav>
            <a href="/">Workspace</a>
            <a href="/runs">Runs</a>
            <a href="/matrix">Matrix</a>
            <a href="/faults">Faults</a>
            <a href="/demo">Demo</a>
            <a href="/login">Login</a>
            <LogoutButton />
          </nav>
        </header>
        <main id="main-content" tabIndex={-1}>
          {children}
        </main>
      </body>
    </html>
  );
}
