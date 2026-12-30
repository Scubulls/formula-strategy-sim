import type { Metadata } from "next";
import { Chakra_Petch, JetBrains_Mono } from "next/font/google";
import "./globals.css";

const chakra = Chakra_Petch({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-display",
});

const jetbrains = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-mono",
});

export const metadata: Metadata = {
  title: "Formula Strategy Sim — Telemetry, Replay & Strategy Lab",
  description:
    "Broadcast-grade Formula 1 telemetry tracker, Battle Mode, counterfactual Monte Carlo race strategy simulator, ML validation, and AI Race Engineer.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="tr" className={`${chakra.variable} ${jetbrains.variable}`}>
      <body className="bg-[#0B0E14] text-slate-100 antialiased overflow-x-hidden font-display">
        {children}
      </body>
    </html>
  );
}
