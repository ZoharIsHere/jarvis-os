import { h, sleep, isTauri } from "../util";
import { core, type SetupStatus, type SecretStatus, type ConnectorStatus } from "../core";
import { press } from "../ui";

export async function openExternal(url: string) {
  if (!/^https?:\/\//i.test(url)) return;
  if (isTauri()) { const { openUrl } = await import("@tauri-apps/plugin-opener"); await openUrl(url); }
  else window.open(url, "_blank", "noopener,noreferrer");
}

/** Interactive SSO sign-in: core names the page, the Tauri shell opens a window, harvests only the session
 *  cookie and posts it to core itself (the cookie never passes through this frontend). */
export async function startSso(connectorId: string): Promise<boolean> {
  const r = await core.api<{ open_window?: string }>(`/setup/login/${encodeURIComponent(connectorId)}`, { method: "POST", body: { mode: "sso" } });
  const url = r.ok ? r.data?.open_window : undefined;
  if (!url) return false;
  if (!isTauri()) { await openExternal(url); return true; }
  const { invoke } = await import("@tauri-apps/api/core");
  try { await invoke("open_sso_window", { url, connectorId }); return true; } catch { return false; }
}

export async function listenSso(fn: (d: { connector: string; ok: boolean; error?: string }) => void): Promise<() => void> {
  if (!isTauri()) return () => {};
  const { listen } = await import("@tauri-apps/api/event");
  return listen<{ connector: string; ok: boolean; error?: string }>("sso-result", (e) => fn(e.payload));
}

export async function fetchSetup(): Promise<SetupStatus | null> {
  const r = await core.api<SetupStatus>("/setup/status");
  return r.ok && r.data ? r.data : null;
}

export function needsSetup(st: SetupStatus | null): boolean {
  return !!st && st.secrets.some((x) => x.kind !== "login" && x.kind !== "sso" && x.required && !x.set);
}

type Step = { kind: "secret"; s: SecretStatus } | { kind: "conn"; c: ConnectorStatus };

export function openSetup(root: HTMLElement, st: SetupStatus, onClose: () => void) {
  const ov = h("div", { class: "ov", role: "dialog", "aria-label": "Setup" });
  const sheet = h("div", { class: "sheet setup" });
  const steps: Step[] = [
    // login-kind secrets are filled through their connector's sign-in form below, never pasted
    ...st.secrets.filter((x) => x.kind !== "login" && x.kind !== "sso").sort((a, b) => Number(b.required) - Number(a.required)).map((s): Step => ({ kind: "secret", s })),
    ...st.connectors.map((c): Step => ({ kind: "conn", c })),
  ];
  let idx = Math.max(0, steps.findIndex((x) => x.kind === "secret" && x.s.required && !x.s.set));
  const nav = h("ol", { class: "steps" }), pane = h("div", { class: "pane" });
  const shut = () => { ov.remove(); window.removeEventListener("keydown", esc); onClose(); };
  const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && !needsSetup(st)) shut(); };
  window.addEventListener("keydown", esc);

  const stepState = (x: Step): "on" | "warn" | "bad" | "off" =>
    x.kind === "secret" ? (x.s.set ? "on" : x.s.required ? "warn" : "off") : x.c.ok ? "on" : x.c.error ? "bad" : "off";

  const drawNav = () => {
    refreshEnter();
    nav.replaceChildren();
    let lastKind = "";
    steps.forEach((x, i) => {
      const k = x.kind === "secret" ? (x.s.required ? "Required keys" : "Optional keys") : "Connectors";
      if (k !== lastKind) { nav.append(h("li", { class: "grp", text: k })); lastKind = k; }
      const name = x.kind === "secret" ? x.s.label : x.c.name;
      const li = h("li", { "aria-current": String(i === idx) }, h("span", { class: `light ${stepState(x)}` }), h("span", { dir: "auto", text: name }));
      li.addEventListener("click", () => { idx = i; draw(); });
      nav.append(li);
    });
  };

  const nextUnset = () => {
    const n = steps.findIndex((x, i) => i > idx && ((x.kind === "secret" && !x.s.set && x.s.required) || (x.kind === "conn" && !x.c.ok && (x.c.kind === "login" || x.c.kind === "sso"))));
    return n;
  };

  const draw = () => {
    drawNav(); pane.replaceChildren(); pane.style.animation = "none"; void pane.offsetWidth; pane.style.animation = "";
    const x = steps[idx];
    if (!x) { pane.append(h("div", { class: "empty", text: "Nothing to configure" })); return; }
    pane.append(h("div", { class: "stepno", text: `STEP ${String(idx + 1).padStart(2, "0")} / ${String(steps.length).padStart(2, "0")}` }));
    if (x.kind === "secret") drawSecret(x.s); else drawConn(x.c);
  };

  const drawSecret = (sec: SecretStatus) => {
    pane.append(h("h3", { dir: "auto", text: sec.label }),
      h("p", { text: sec.set ? "Stored in the Windows Credential Manager. Paste a new value to replace it." : sec.required ? "Required. Open the page, copy the key, then paste it below. It is sent straight to the Windows Credential Manager and never written to disk." : "Optional. Paste it below if you want this capability." }));
    const open = h("button", { class: "btn", text: "Open key page ↗" }); press(open);
    open.onclick = () => openExternal(sec.help_url);
    const input = h("input", { type: "password", placeholder: "Paste key here · Ctrl+V", autocomplete: "off", spellcheck: "false", "aria-label": sec.label });
    const msg = h("div", { class: "okmsg" });
    const field = h("label", { class: "field" }, input);
    const submit = async (val: string) => {
      val = val.trim(); if (!val) return;
      input.disabled = true; msg.className = "mono"; msg.textContent = "Sealing…";
      const r = await core.api("/setup/secret", { method: "POST", body: { name: sec.name, value: val } });
      input.value = "";
      if (r.ok) {
        sec.set = true; msg.className = "okmsg"; msg.textContent = "Sealed in credential manager"; drawNav();
        await sleep(750); const n = nextUnset(); if (n >= 0) { idx = n; draw(); } else if (!needsSetup(st)) { idx = Math.min(steps.length - 1, idx + 1); draw(); }
      } else { input.disabled = false; msg.className = "errmsg"; msg.textContent = r.status === 0 ? "Core unreachable" : "Rejected by core"; input.focus(); }
    };
    input.addEventListener("paste", () => setTimeout(() => submit(input.value), 0));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(input.value); });
    pane.append(open, field, msg);
    setTimeout(() => input.focus(), 60);
  };

  const drawConn = (c: ConnectorStatus) => {
    pane.append(h("h3", { dir: "auto", text: c.name }),
      h("p", { text: c.ok ? "Connected and responding." : c.error ? `Not connected: ${c.error}` : "Not connected yet." }));
    if (c.kind === "sso") {
      const msg = h("div", { class: "okmsg" });
      const go = h("button", { class: "btn go", text: c.id === "inbar" ? (c.ok ? "Re-link Inbar" : "Open Inbar sign-in") : (c.ok ? "Re-link with Microsoft" : "Sign in with Microsoft") }); press(go);
      go.onclick = async () => {
        msg.className = "mono"; msg.textContent = "Opening sign-in window…";
        const ok = await startSso(c.id);
        if (!ok) { msg.className = "errmsg"; msg.textContent = "Could not open the sign-in window"; return; }
        msg.textContent = "Finish signing in; the window closes by itself";
        const off = (await listenSso((d) => {
          if (d.connector !== c.id) return;
          if (d.ok) { c.ok = true; c.error = null; msg.className = "okmsg"; msg.textContent = "Linked · session cookie sealed"; drawNav(); }
          else { msg.className = "errmsg"; msg.textContent = `${c.name} did not link${d.error ? `: ${d.error}` : ""}. Try again.`; }
          off();
        }));
      };
      pane.append(h("div", { class: "acts" }, go, msg));
    }
    if (c.kind === "login") {
      const fields = c.fields?.length ? c.fields : [{ name: "username", label: "Username" }, { name: "password", label: "Password", secret: true }];
      const inputs = fields.map((f) => h("input", { type: f.secret || f.name === "password" ? "password" : "text", placeholder: f.label, autocomplete: "off", spellcheck: "false", name: f.name, "aria-label": f.label }));
      const msg = h("div", { class: "okmsg" });
      const go = h("button", { class: "btn go", text: "Sign in" }); press(go);
      const submit = async () => {
        const body: Record<string, string> = {}; inputs.forEach((i) => (body[i.name] = i.value));
        go.setAttribute("disabled", ""); msg.className = "mono"; msg.textContent = "Authenticating…";
        const r = await core.api<{ error?: string }>(`/setup/login/${encodeURIComponent(c.id)}`, { method: "POST", body });
        inputs.forEach((i) => (i.value = "")); go.removeAttribute("disabled");
        if (r.ok) { c.ok = true; c.error = null; msg.className = "okmsg"; msg.textContent = "Signed in · token sealed"; drawNav(); }
        else { msg.className = "errmsg"; msg.textContent = r.data?.error ? String(r.data.error).slice(0, 80) : "Sign-in failed"; }
      };
      go.onclick = submit; inputs.forEach((i) => i.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); }));
      pane.append(...inputs.map((i) => h("label", { class: "field" }, i)), h("div", { class: "acts" }, go, msg));
      setTimeout(() => inputs[0]?.focus(), 60);
    }
  };

  const enter = h("button", { class: "btn go", text: "Enter HUD" }); press(enter);
  enter.onclick = shut;
  const sh = h("div", { class: "sh" }, h("h2", { text: "Systems setup" }), h("span", { class: "mono", style: "margin-left:auto", text: "Keys go straight to the keyring" }));
  const right = h("div", { style: "display:flex;flex-direction:column;gap:16px" }, pane, h("div", { style: "display:flex;justify-content:flex-end;gap:12px" }, enter));
  sheet.append(sh, nav, right); ov.append(sheet); root.append(ov);
  const refreshEnter = () => { enter.textContent = needsSetup(st) ? "Skip for now" : "Enter HUD"; };
  draw();
}
