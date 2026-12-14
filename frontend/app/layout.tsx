import "./globals.css";
import type { Metadata } from "next";
import Script from "next/script";
import { SessionGuard } from "@/components/SessionGuard";
import { CustomerMobileNav } from "@/components/CustomerMobileNav";

export const metadata: Metadata = {
  title: "NetAccess Systems Nigeria",
  description: "Reliable broadband plans from NetAccess Systems Nigeria.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <Script id="theme-init" strategy="beforeInteractive">
          {`try { document.documentElement.dataset.theme = localStorage.getItem("netaccess_theme") === "dark" ? "dark" : "light"; } catch {}`}
        </Script>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link href="https://fonts.googleapis.com/css2?family=Barlow+Semi+Condensed:wght@500;600;700;800&family=DM+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
      </head>
      <body>
        <SessionGuard />
        {children}
        <CustomerMobileNav />
        <Script id="tawk-to" strategy="afterInteractive">
          {`var Tawk_API = Tawk_API || {}, Tawk_LoadStart = new Date();
(function () {
  var s1 = document.createElement("script"), s0 = document.getElementsByTagName("script")[0];
  s1.async = true;
  s1.src = "https://embed.tawk.to/6b1fc174c3e25143d2306799/1k9q0ndej";
  s1.charset = "UTF-8";
  s1.setAttribute("crossorigin", "*");
  s0.parentNode.insertBefore(s1, s0);
})();`}
        </Script>
      </body>
    </html>
  );
}
