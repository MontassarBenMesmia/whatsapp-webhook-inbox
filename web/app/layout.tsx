import "@fontsource-variable/schibsted-grotesk";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "WhatsApp Webhook Inbox",
  description: "What happens to WhatsApp updates that arrive twice, late, forged or during a crash.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#e6ecf3" },
    { media: "(prefers-color-scheme: dark)", color: "#14202f" },
  ],
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
