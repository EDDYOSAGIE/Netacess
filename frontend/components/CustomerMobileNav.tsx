"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { auth } from "@/lib/api";

const items = [
  { href: "/", label: "Home", icon: "home" },
  { href: "/#plans", label: "Plans", icon: "bolt" },
  { href: "/profile#transaction-history", label: "Payments", icon: "receipt" },
  { href: "/profile", label: "Profile", icon: "user" },
] as const;

function NavIcon({ name }: { name: (typeof items)[number]["icon"] }) {
  const paths = {
    home: <><path d="m3 10 9-7 9 7" /><path d="M5 9v12h14V9M9 21v-7h6v7" /></>,
    bolt: <path d="m13 2-3 9h7l-6 11 2-9H6l7-11Z" />,
    receipt: <><path d="M5 3h14v18l-3-2-4 2-4-2-3 2V3Z" /><path d="M8 8h8M8 12h8" /></>,
    user: <><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>,
  };
  return <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>;
}

export function CustomerMobileNav() {
  const pathname = usePathname();
  const [signedIn, setSignedIn] = useState(false);
  const [hash, setHash] = useState("");

  useEffect(() => {
    const updateHash = () => setHash(window.location.hash);
    updateHash();
    window.addEventListener("hashchange", updateHash);
    return () => window.removeEventListener("hashchange", updateHash);
  }, [pathname]);

  useEffect(() => {
    const update = () => setSignedIn(Boolean(auth.get()));
    update();
    window.addEventListener("netacess:token-change", update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener("netacess:token-change", update);
      window.removeEventListener("storage", update);
    };
  }, [pathname]);

  useEffect(() => {
    document.body.classList.toggle("has-mobile-nav", signedIn && !pathname.startsWith("/admin") && pathname !== "/staff-login");
    return () => document.body.classList.remove("has-mobile-nav");
  }, [pathname, signedIn]);

  if (!signedIn || (pathname !== "/" && pathname !== "/profile")) return null;

  return (
    <nav className="customer-mobile-nav" aria-label="Customer navigation">
      {items.map(({ href, label, icon }) => {
        const active = label === "Home" ? pathname === "/" && !hash : label === "Plans" ? pathname === "/" && hash === "#plans" : label === "Payments" ? pathname === "/profile" && hash === "#transaction-history" : pathname === "/profile" && hash !== "#transaction-history";
        return <Link key={label} href={href} className={active ? "active" : ""}><NavIcon name={icon} /><span>{label}</span></Link>;
      })}
    </nav>
  );
}
