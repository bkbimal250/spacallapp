import React from 'react';
import CopyButton from './CopyButton';

export const buildWidgetCode = (form = {}) => `<div id="mastercall-form"></div>

<script
 src="https://apibackend.mastercall.in/forms/widget.js" defer
 data-key="${form.form_key || 'FORM_KEY'}"
 data-primary-color="${form.primary_color || '#BD9B5F'}"
 data-button-color="${form.button_color || '#25D366'}"
 data-radius="${form.border_radius || '20'}"
 data-theme="${form.theme || 'dark'}">
</script>`;

export const buildReactExample = (form = {}) => `"use client";

import { useEffect, useState } from "react";

const api = "https://apibackend.mastercall.in/api/v1/web-leads";
const formKey = ${JSON.stringify(form.form_key || 'FORM_KEY')};

export default function AppointmentForm() {
  const [config, setConfig] = useState(null);
  const [feedback, setFeedback] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetch(api + "/config/" + encodeURIComponent(formKey) + "/", {
      signal: controller.signal,
      cache: "no-store"
    })
      .then((response) => {
        if (!response.ok) throw new Error("Unable to load the form.");
        return response.json();
      })
      .then(setConfig)
      .catch((error) => {
        if (error.name !== "AbortError") setFeedback(error.message);
      });
    return () => controller.abort();
  }, []);

  async function handleSubmit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = Object.fromEntries(new FormData(form));
    setSubmitting(true);
    setFeedback("");
    try {
      const response = await fetch(api + "/submit/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...fields,
          form_key: formKey,
          submitted_from_url: window.location.href
        })
      });
      const data = await response.json();
      if (!response.ok) {
        const error = data.phone || data.service_id || data.appointment_date ||
          data.name || data.form_key || data.message || data.detail;
        throw new Error(Array.isArray(error) ? error[0] :
          error || "Please check the form and try again.");
      }
      setFeedback(data.message);
      form.reset();
    } catch (error) {
      setFeedback(error.message);
    } finally {
      setSubmitting(false);
    }
  }

  if (!config) return <p role="status">{feedback || "Loading form..."}</p>;
  if (!config.is_active) return <p>This form is closed.</p>;
  if (!config.services.length) return <p>No services are available.</p>;

  return (
    <form onSubmit={handleSubmit}>
      <h2>{config.form_title}</h2>
      <label>Name <input name="name" autoComplete="name" maxLength={150} required /></label>
      <label>Phone <input name="phone" type="tel" autoComplete="tel" maxLength={20} required /></label>
      <label>
        Service
        <select name="service_id" defaultValue="" required>
          <option value="">Select a service</option>
          {config.services.map((service) => (
            <option key={service.id} value={service.id}>{service.name}</option>
          ))}
        </select>
      </label>
      <label>Appointment date <input name="appointment_date" type="date" required /></label>
      <button type="submit" disabled={submitting}>
        {submitting ? "Submitting..." : config.submit_button_text}
      </button>
      <p role="status">{feedback}</p>
    </form>
  );
}`;

const CodeBlock = ({ title, code }) => (
    <div className="rounded-xl border border-border bg-background p-4">
        <div className="mb-3 flex items-center justify-between gap-3">
            <h3 className="text-sm font-semibold text-text-primary">{title}</h3>
            <CopyButton value={code} label="Copy" />
        </div>
        <pre className="custom-scrollbar overflow-auto whitespace-pre-wrap rounded-lg bg-card p-3 text-xs text-text-secondary">{code}</pre>
    </div>
);

const WebsiteFormIntegrationCode = ({ form }) => (
    <div className="grid gap-4 lg:grid-cols-2">
        <CodeBlock title="HTML Widget Script" code={buildWidgetCode(form)} />
        <CodeBlock title="React/Next.js Form" code={buildReactExample(form)} />
    </div>
);

export default WebsiteFormIntegrationCode;
