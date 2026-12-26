// Samples for `semgrep --test`: each "ruleid" line must be flagged on the next line, each "ok" must not.
// Never imported or run.

// ruleid: benems-no-rsc-packages, benems-no-rsc-in-manifests
import { renderToPipeableStream } from "react-server-dom-webpack/server";
// ruleid: benems-no-rsc-packages, benems-no-rsc-in-manifests
import rsc from "@vitejs/plugin-rsc";
// ok: benems-no-rsc-packages, benems-no-rsc-in-manifests
import { createRoot } from "react-dom/client";

export function sinks(element: HTMLElement, text: string) {
  // ruleid: benems-no-dynamic-code-or-innerhtml
  eval(text);
  // ruleid: benems-no-dynamic-code-or-innerhtml
  new Function(text);
  // ruleid: benems-no-dynamic-code-or-innerhtml
  element.innerHTML = text;
  // ruleid: benems-no-dom-html-sinks
  element.outerHTML = text;
  // ruleid: benems-no-dom-html-sinks
  element.insertAdjacentHTML("beforeend", text);
  // ruleid: benems-no-dom-html-sinks
  document.write(text);
  // ruleid: benems-no-dom-html-sinks
  document.writeln(text);
  // ok: benems-no-dynamic-code-or-innerhtml
  // ok: benems-no-dom-html-sinks
  element.textContent = text;
  createRoot(element);
  renderToPipeableStream(rsc);
}

export function Card({ html }: { html: string }) {
  // ruleid: benems-no-dangerously-set-inner-html
  const unsafe = <div dangerouslySetInnerHTML={{ __html: html }} />;
  // ok: benems-no-dangerously-set-inner-html
  const safe = <div>{html}</div>;
  return html ? safe : unsafe;
}

export async function keys(data: ArrayBuffer, base: CryptoKey) {
  // ruleid: benems-no-extractable-crypto-key
  await crypto.subtle.generateKey("Ed25519", true, ["sign"]);
  // ruleid: benems-no-extractable-crypto-key
  await crypto.subtle.importKey("raw", data, "AES-GCM", true, ["decrypt"]);
  // ruleid: benems-no-extractable-crypto-key
  await crypto.subtle.deriveKey("HKDF", base, "AES-GCM", true, ["decrypt"]);
  // ruleid: benems-no-extractable-crypto-key
  await crypto.subtle.unwrapKey("raw", data, base, "AES-KW", "AES-GCM", true, ["decrypt"]);
  // ruleid: benems-no-extractable-crypto-key
  const options = { extractable: true };
  // ok: benems-no-extractable-crypto-key
  await crypto.subtle.generateKey("Ed25519", false, ["sign"]);
  return options;
}

export function storage(storageKey: string, surveyAnswers: string, theme: string) {
  // ruleid: benems-no-secrets-in-local-storage
  localStorage.getItem("benems.activeGrant");
  // ruleid: benems-no-secrets-in-local-storage
  window.localStorage.setItem("benems.mls.state", theme);
  // ruleid: benems-no-secrets-in-local-storage
  localStorage.setItem("benems.saved", surveyAnswers);
  // ruleid: benems-no-secrets-in-local-storage
  localStorage.workspaceId = theme;
  // ok: benems-no-secrets-in-local-storage
  localStorage.setItem(storageKey, theme);
  // ok: benems-no-secrets-in-local-storage
  localStorage.getItem("benems.theme");
  // ok: benems-no-secrets-in-local-storage
  localStorage.key(0);
}
