import type { Metadata } from "next";

import "./globals.css";

import { LogoutButton } from "@/components/logout-button";

export const metadata: Metadata = {
  title: "ActionSemantics Lab",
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
        <main>{children}</main>
      </body>
    </html>
  );
}
