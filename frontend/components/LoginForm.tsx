"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Header } from "@/components/Header";
import { PasswordInput } from "@/components/PasswordInput";
import { api, ApiError, auth } from "@/lib/api";

export function LoginForm({ staffMode = false }: { staffMode?: boolean }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    if (staffMode) {
      if (!password) { setErr("Enter your staff password."); return; }
      setBusy(true);
      try {
        const result = await api<{ token: string }>("/api/auth/staff/login", { body: { password } });
        auth.set(result.token);
        sessionStorage.setItem("netacess_next", "/admin");
        router.replace("/admin");
      } catch (x) {
        const error = x as ApiError;
        setErr(error.status === 401
          ? "That password did not match a staff account. Contact the system administrator if you need access."
          : error.message || "Could not sign in right now.");
      } finally { setBusy(false); }
      return;
    }
    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail) { setErr("Enter your email address."); return; }
    if (!password) { setErr("Enter your password."); return; }
    setBusy(true);
    try {
      const result = await api<{ token: string; user: { is_staff?: boolean } }>("/api/auth/login", {
        body: { email: normalizedEmail, password },
      });
      auth.set(result.token);
      const next = sessionStorage.getItem("netacess_next");
      sessionStorage.removeItem("netacess_next");
      sessionStorage.removeItem("netacess_signup");
      const safeNext = next?.startsWith("/") && !next.startsWith("//") ? next : null;
      if (result.user?.is_staff) {
        router.replace(safeNext && safeNext !== "/profile" ? safeNext : "/admin");
      } else {
        router.replace(safeNext && safeNext !== "/admin" ? safeNext : "/profile");
      }
    } catch (x) {
      const error = x as ApiError;
      setErr(error.status === 401
        ? "Email or password is incorrect. Check your details and try again."
        : error.status === 429
          ? "Too many sign-in attempts. Wait a minute and try again."
          : error.message || "Something went wrong");
    } finally { setBusy(false); }
  }

  return (
    <>
      <Header />
      <div className="authwrap">
        <form className="card authcard" onSubmit={submit}>
          <h2>{staffMode ? "Staff sign in" : "Log in"}</h2>
          <p className="lead" style={{ fontSize: 15 }}>
            {staffMode
                ? "Enter your staff password to continue to the admin workspace."
              : "Enter your email and password to access your account."}
          </p>
          {staffMode ? (
            <div className="field"><label htmlFor="staff-password">Password</label><PasswordInput id="staff-password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
          ) : (
            <>
              <div className="field"><label htmlFor="login-email">Email</label><input id="login-email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></div>
              <div className="field"><label htmlFor="login-password">Password</label><PasswordInput id="login-password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
              <div style={{ textAlign: "right", fontSize: 14 }}><Link href="/forgot-password" style={{ color: "var(--blue)", fontWeight: 700 }}>Forgot password?</Link></div>
            </>
          )}
          {err && <div className="alert bad" role="alert"><div>{err}</div></div>}
          <button className="btn" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
          {!staffMode && <span className="hint" style={{ textAlign: "center" }}>New here? <Link href="/signup" style={{ color: "var(--blue)", fontWeight: 700 }}>Create an account</Link></span>}
          {staffMode && <span className="hint" style={{ textAlign: "center" }}>Staff access only</span>}
        </form>
      </div>
    </>
  );
}