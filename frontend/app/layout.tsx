import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { AppShell } from "@/components/app-shell";

import "./globals.css";

export const metadata: Metadata = {
  title: "Vitta — your financial companion",
  description: "A calm, honest way to understand your money.",
  applicationName: "Vitta",
  appleWebApp: { capable: true, title: "Vitta", statusBarStyle: "default" },
  formatDetection: { telephone: false }, // amounts like 1800 2662 aren't phone links
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover", // draw under notches; safe-area padding in globals.css keeps text clear
  themeColor: "#214c3b",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
