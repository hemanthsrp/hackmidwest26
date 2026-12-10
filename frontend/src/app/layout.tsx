import type { Metadata } from "next";
import { connection } from "next/server";
import { DM_Sans, Manrope } from "next/font/google";
import "./globals.css";
import { Providers } from "@/components/providers";
// Self-hosted by Next at build time, so visitors never contact Google.
const dmSans = DM_Sans({ subsets: ["latin"], variable: "--font-dm-sans" });
const manrope = Manrope({ subsets: ["latin"], variable: "--font-manrope" });
export const metadata: Metadata = {
  title: "Folio — Your market, in perspective",
  description:
    "A considered view of your portfolio, market research, and the stories behind the numbers.",
};
export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Render every page per request: the Content-Security-Policy nonce from
  // proxy.ts only reaches pages that are not prerendered at build time.
  await connection();
  return (
    <html
      lang="en"
      className={`${dmSans.variable} ${manrope.variable}`}
      suppressHydrationWarning
    >
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
