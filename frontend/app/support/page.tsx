"use client";

import { useState } from "react";
import { Header } from "@/components/Header";

const topics = [
  { title: "My access code is not working", event: "access_code_help" },
  { title: "I paid but did not get a code", event: "payment_code_help" },
  { title: "Help me choose a plan", event: "plan_help" },
];

type TawkWindow = Window & {
  Tawk_API?: {
    maximize?: () => void;
    addEvent?: (name: string, metadata?: Record<string, string>) => void;
  };
};

export default function SupportPage() {
  const [message, setMessage] = useState("");

  function openSupport(event: string) {
    const tawk = (window as TawkWindow).Tawk_API;
    if (!tawk?.maximize) {
      setMessage("Chat is still loading. Please use the chat button in the corner or email info@netaccessint.com.");
      return;
    }
    tawk.addEvent?.("customer_support_topic", { topic: event });
    tawk.maximize();
  }

  return (
    <>
      <Header />
      <main className="support-page">
        <div className="support-heading">
          <span className="profile-eyebrow">NETACCESS CUSTOMER CARE</span>
          <h1>Support</h1>
          <p>We are here to help with your access code, payments, and plan.</p>
        </div>
        <div className="support-greeting">Hi there, how can we help you today?</div>
        <section className="support-topics" aria-label="Choose a support topic">
          {topics.map((topic) => (
            <button key={topic.event} type="button" className="support-topic" onClick={() => openSupport(topic.event)}>
              <span>{topic.title}</span><span aria-hidden="true">›</span>
            </button>
          ))}
        </section>
        {message && <p className="alert info" role="status">{message}</p>}
        <p className="support-email">You can also reach us at <a href="mailto:info@netaccessint.com">info@netaccessint.com</a>.</p>
      </main>
    </>
  );
}
