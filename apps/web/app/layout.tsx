import type { Metadata } from "next";
import { locale, strings } from "../lib/strings.ts";
import "./globals.css";

export const metadata: Metadata = {
  title: strings.app.name,
  description: strings.app.description,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang={locale}>
      <body>{children}</body>
    </html>
  );
}
