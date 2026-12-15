"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import Link from "next/link";
import { Header } from "@/components/Header";
import { PasswordInput } from "@/components/PasswordInput";
import { PhoneNumberField, toE164PhoneNumber } from "@/components/PhoneNumberField";
import { api, ApiError, auth } from "@/lib/api";
import type { CountryCode } from "libphonenumber-js";

export default function Signup() {
  const r = useRouter();
  const [f, setF] = useState({ full_name: "", phone: "", email: "", password: "", password_confirm: "" });
  const [country, setCountry] = useState<CountryCode>("NG");
  const [policiesAccepted, setPoliciesAccepted] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    const phone = toE164PhoneNumber(f.phone, country);
    if (!phone) return setErr("Enter a valid phone number for the selected country.");
    if (f.password !== f.password_confirm) return setErr("Passwords do not match.");
    setBusy(true);
    try {
      const result = await api<{ token: string }>("/api/auth/signup", {
        body: { ...f, phone, policies_accepted: policiesAccepted },
      });
      auth.set(result.token);
      sessionStorage.removeItem("netacess_signup");
      const next = sessionStorage.getItem("netacess_next");
      sessionStorage.removeItem("netacess_next");
      const safeNext = next?.startsWith("/") && !next.startsWith("//") ? next : null;
      r.replace(safeNext || "/#plans");
    } catch (x) {
      setErr(x instanceof ApiError ? x.message : "Something went wrong");
    } finally { setBusy(false); }
  }

  return (
    <>
      <Header />
      <div className="authwrap mobile-auth-page mobile-signup-page">
        <div className="authintro">
          <button type="button" className="mobile-auth-back" onClick={() => r.back()} aria-label="Go back">←</button>
          <span className="profile-eyebrow">YOUR ACCOUNT</span>
          <h1>Create your account</h1>
          <p className="lead">Use your email and password to sign in. Email codes are only used for password recovery.</p>
        </div>
        <form className="card authcard mobile-auth-card" onSubmit={submit}>
          <h2 className="mobile-form-heading">Your details</h2>
          <div className="field"><label htmlFor="n">Full name</label><input id="n" required value={f.full_name} onChange={set("full_name")} /></div>
          <div className="field"><label htmlFor="p">Phone number</label><PhoneNumberField value={f.phone} country={country} onValueChange={(phone) => setF({ ...f, phone })} onCountryChange={setCountry} /><span className="hint">Payment access codes will be sent to this number.</span></div>
          <div className="field"><label htmlFor="e">Email</label><input id="e" type="email" autoComplete="email" required placeholder="you@example.com" value={f.email} onChange={set("email")} /><span className="hint">Used to sign in and recover your password.</span></div>
          <div className="field"><label htmlFor="password">Password</label><PasswordInput id="password" autoComplete="new-password" minLength={8} required value={f.password} onChange={set("password")} /></div>
          <div className="field"><label htmlFor="password-confirm">Confirm password</label><PasswordInput id="password-confirm" autoComplete="new-password" minLength={8} required value={f.password_confirm} onChange={set("password_confirm")} /></div>
          <label className="consent-field" htmlFor="policies">
            <input id="policies" type="checkbox" required checked={policiesAccepted} onChange={(e) => setPoliciesAccepted(e.target.checked)} />
            <span>I agree to the <Link href="/terms" target="_blank">Terms of Service</Link> and acknowledge the <Link href="/privacy" target="_blank">Privacy Notice</Link>.</span>
          </label>
          {err && <div className="alert bad" role="alert"><div>{err}</div></div>}
          <button className="btn" disabled={busy}>{busy ? "Creating account…" : "Create account"}</button>
          <span className="hint mobile-policy-note" style={{ textAlign: "center" }}>Draft policies require review before launch.</span>
          <span className="mobile-auth-switch">Have an account? <Link href="/login">Log in</Link></span>
        </form>
      </div>
    </>
  );
}
