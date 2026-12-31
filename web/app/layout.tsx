import type { Metadata } from "next";
import {
  Google_Sans_Flex,
  Kantumruy_Pro,
  Noto_Sans_Khmer,
  Nunito_Sans,
} from "next/font/google";
import "./globals.css";

const googleSans = Google_Sans_Flex({
  axes: ["opsz"],
  subsets: ["latin"],
  variable: "--font-google-sans-flex",
  display: "swap",
  adjustFontFallback: false,
});
const kantumruyPro = Kantumruy_Pro({
  subsets: ["khmer", "latin"],
  variable: "--font-kantumruy-pro",
  display: "swap",
});
const notoSansKhmer = Noto_Sans_Khmer({
  subsets: ["khmer"],
  variable: "--font-noto-sans-khmer",
  display: "swap",
});
const nunitoSans = Nunito_Sans({
  subsets: ["latin"],
  variable: "--font-khqr-nunito",
  display: "swap",
});

export const metadata: Metadata = {
  title: "ISTAD Market | Secure checkout",
  description: "Shop ISTAD products and check out securely with Bakong KHQR or Stripe.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${googleSans.variable} ${kantumruyPro.variable} ${notoSansKhmer.variable}`}>
      <body className={nunitoSans.variable}>{children}</body>
    </html>
  );
}
