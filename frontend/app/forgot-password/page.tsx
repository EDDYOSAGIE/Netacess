"use client";
import Link from "next/link";
import { useState } from "react";
import { Header } from "@/components/Header";
import { PasswordInput } from "@/components/PasswordInput";
import { api, ApiError } from "@/lib/api";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [passwordConfirm, setPasswordConfirm] = useState("");
  const [sent, setSent] = useState(false);
  const [completed, setCompleted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  async function requestCode(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      await api("/api/auth/otp/send", { body: { email, purpose: "reset" } });
      setSent(true);
    } catch (x) {
      setErr(x instanceof ApiError ? x.message : "Could not request a reset code.");
    } finally { setBusy(false); }
  }

  async function resetPassword(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      await api("/api/auth/password/reset", {
        body: { email, code, password, password_confirm: passwordConfirm },
      });
      setCompleted(true);
    } catch (x) {
      setErr(x instanceof ApiError ? x.message : "Could not reset your password.");
    } finally { setBusy(false); }
  }

  return (
    <>
      <Header />
      <div className="authwrap">
        <form className="card authcard" onSubmit={completed ? undefined : sent ? resetPassword : requestCode}>
          <h2>{completed ? "Password updated" : "Forgot password"}</h2>
          {completed ? (
            <>
              <p className="lead" style={{ fontSize: 15 }}>Your password has been changed. Sign in with your new password.</p>
              <Link className="btn" href="/login">Return to login</Link>
            </>
          ) : (
            <>
              <p className="lead" style={{ fontSize: 15 }}>
                {sent ? "Enter the code sent to your email and choose a new password." : "Enter the email address on your account and we’ll send a recovery code."}
              </p>
              <div className="field"><label htmlFor="recovery-email">Email</label><input id="recovery-email" type="email" autoComplete="email" required disabled={sent} value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></div>
              {sent && <>
                <div className="field"><label htmlFor="recovery-code">Recovery code</label><input id="recovery-code" inputMode="numeric" autoComplete="one-time-code" required pattern="[0-9]{6}" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} /></div>
                <div className="field"><label htmlFor="recovery-password">New password</label><PasswordInput id="recovery-password" autoComplete="new-password" minLength={8} required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
                <div className="field"><label htmlFor="recovery-password-confirm">Confirm new password</label><PasswordInput id="recovery-password-confirm" autoComplete="new-password" minLength={8} required value={passwordConfirm} onChange={(e) => setPasswordConfirm(e.target.value)} /></div>
              </>}
              {err && <div className="alert bad" role="alert"><div>{err}</div></div>}
              <button className="btn" disabled={busy}>{busy ? "Please wait…" : sent ? "Reset password" : "Send recovery code"}</button>
              <span className="hint" style={{ textAlign: "center" }}>Remembered it? <Link href="/login">Return to login</Link></span>
            </>
          )}
        </form>
      </div>
    </>
  );
}