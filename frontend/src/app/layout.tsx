import type { Metadata } from "next";
import Link from "next/link";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Glasses Finder", template: "%s | Glasses Finder" },
  description: "Find glasses frames by gender, lens width and bridge width.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en-GB">
      <body>
        <header>
          <Link href="/">Glasses Finder</Link>
        </header>
        {children}
      </body>
    </html>
  );
}
