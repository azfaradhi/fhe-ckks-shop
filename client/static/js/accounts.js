import { apiJson, downloadBlob } from "./api.js";
import { arrayBufferToBase64, clearNode, copyText, el, showBanner, withBusy } from "./dom.js";
import { clearAccountScopedResults, getAccountsList, getActiveAccountObj, state } from "./state.js";

export function populateProfileSelect(selectEl, preserveValue) {
  const prev = preserveValue ? selectEl.value : "";
  clearNode(selectEl);
  const profiles = (state.status && state.status.profiles) || {};
  for (const name of Object.keys(profiles).sort()) {
    const p = profiles[name];
    const label = `Profile ${name} (N=${p.poly_modulus_degree}, delta=2^${p.scale_bits}, slots=${p.slot_count})`;
    selectEl.appendChild(el("option", { value: name, text: label }));
  }
  if (prev && profiles[prev]) {
    selectEl.value = prev;
  }
}

export function updateActivateKeyNote() {
  const input = document.getElementById("activate-user-id");
  const profileSelect = document.getElementById("activate-profile");
  const note = document.getElementById("activate-key-note");
  const uid = input.value.trim();
  if (!uid) {
    note.textContent = "Enter a user ID to check local keys.";
    profileSelect.disabled = false;
    return;
  }
  const existing = getAccountsList().find((a) => a.user_id === uid);
  if (existing) {
    profileSelect.value = existing.profile;
    profileSelect.disabled = true;
    note.textContent = `Local keys for '${uid}' found (Profile ${existing.profile}). Activation will use these keys.`;
  } else {
    profileSelect.disabled = false;
    note.textContent = `No local keys for '${uid}'. New keys will be generated automatically using the selected profile.`;
  }
}

export function renderStatusAndAccounts() {
  const st = state.status;
  if (!st) return;

  const badge = document.getElementById("server-status-badge");
  if (badge) {
    if (st.server_reachable) {
      badge.className = "sw-badge sw-badge-solid";
      badge.textContent = "Connected";
    } else {
      badge.className = "sw-badge sw-badge-accent";
      badge.textContent = "Server unreachable";
    }
  }
  const serverUrlEl = document.getElementById("server-url-text");
  if (serverUrlEl) {
    serverUrlEl.textContent = st.server_url || "-";
  }

  const accounts = getAccountsList();
  const activeObj = getActiveAccountObj();
  const activeLabel = document.getElementById("active-account-label");
  const profileBadge = document.getElementById("active-profile-badge");

  if (activeObj) {
    activeLabel.textContent = activeObj.user_id;
    profileBadge.textContent = `Profile ${activeObj.profile}`;
    profileBadge.classList.remove("hidden");
  } else {
    activeLabel.textContent = "---";
    profileBadge.classList.add("hidden");
  }

  // Profile dropdowns
  populateProfileSelect(document.getElementById("keygen-profile"), true);
  populateProfileSelect(document.getElementById("activate-profile"), true);

  // Disable export actions when no account is logged in
  const hasActive = Boolean(activeObj);
  for (const btn of document.querySelectorAll('[data-action="download-key"], #btn-show-public-keys, #btn-show-secret-key')) {
    btn.disabled = !hasActive;
  }

  // Account datalist and inspect selector
  const datalist = document.getElementById("local-accounts-datalist");
  const inspectSelect = document.getElementById("inspect-user-select");
  const prevInspect = inspectSelect.value;

  clearNode(datalist);
  clearNode(inspectSelect);

  if (accounts.length === 0) {
    inspectSelect.appendChild(el("option", { value: "", text: "(No accounts)" }));
  } else {
    for (const acc of accounts) {
      datalist.appendChild(el("option", { value: acc.user_id }));
      inspectSelect.appendChild(el("option", { value: acc.user_id, text: `${acc.user_id} (Profile ${acc.profile})` }));
    }
    inspectSelect.value = accounts.some((a) => a.user_id === prevInspect)
      ? prevInspect
      : (activeObj ? activeObj.user_id : accounts[0].user_id);
  }

  // Accounts table
  const tbody = document.getElementById("accounts-tbody");
  clearNode(tbody);
  if (accounts.length === 0) {
    tbody.appendChild(
      el("tr", null, [
        el("td", { colspan: "6", text: "No accounts yet. Create new keys or import existing keys." }),
      ])
    );
  } else {
    for (const acc of accounts) {
      const btnUse = el("button", {
        type: "button",
        className: acc.is_active ? "sw-btn sw-btn-default sw-btn-sm" : "sw-btn sw-btn-primary sw-btn-sm",
        text: acc.is_active ? "Logged in" : "Log in",
        disabled: acc.is_active,
        onClick: () => handleUseAccount(acc.user_id, btnUse),
      });
      const btnVal = el("button", {
        type: "button",
        className: "sw-btn sw-btn-default sw-btn-sm",
        text: "Validate Keys",
        onClick: () => handleValidateKeys(acc.user_id, btnVal),
      });
      const btnDel = el("button", {
        type: "button",
        className: "sw-btn sw-btn-accent sw-btn-sm",
        text: "Delete",
        onClick: () => handleDeleteAccount(acc.user_id, btnDel),
      });
      tbody.appendChild(
        el("tr", null, [
          el("td", { className: "mono", text: acc.user_id }),
          el("td", { text: `Profile ${acc.profile}` }),
          el("td", { className: "mono", text: acc.key_dir }),
          el("td", { text: acc.activated ? "Activated" : "Not activated" }),
          el("td", null, [
            el("span", {
              className: acc.is_active ? "sw-badge sw-badge-solid" : "sw-badge sw-badge-quiet",
              text: acc.is_active ? "Logged in" : "Logged out",
            }),
          ]),
          el("td", null, [el("div", { className: "btn-group" }, [btnUse, btnVal, btnDel])]),
        ])
      );
    }
  }

  updateActivateKeyNote();
}

export async function refreshStatus() {
  try {
    state.status = await apiJson("/local/status");
    renderStatusAndAccounts();
    if (!state.status.server_reachable && state.status.server_error) {
      showBanner("info", `Local mode: ${state.status.server_error}`);
    }
  } catch (err) {
    showBanner("err", `Failed to load client status: ${err.message}`);
  }
}

export async function handleUseAccount(userId, btn) {
  if (!userId) return;
  try {
    await withBusy(btn, "Selecting...", async () => {
      await apiJson("/local/accounts/use", {
        method: "POST",
        body: { user_id: userId },
      });
      clearAccountScopedResults();
      await refreshStatus();
      showBanner("ok", `Logged in as '${userId}'.`);
    });
  } catch (err) {
    showBanner("err", err.message);
  }
}

export async function handleDeleteAccount(userId, btn) {
  if (!userId) return;
  const ok = window.confirm(
    `Delete account '${userId}' and its keys? Without a key backup, server data for this account cannot be decrypted.`
  );
  if (!ok) return;

  try {
    await withBusy(btn, "Deleting...", async () => {
      const res = await apiJson("/local/accounts/delete", {
        method: "POST",
        body: { user_id: userId },
      });
      if (res.was_active) {
        clearAccountScopedResults();
      }
      await refreshStatus();
      showBanner("ok", `Deleted account '${userId}'.`);
    });
  } catch (err) {
    showBanner("err", err.message);
  }
}

export async function handleValidateKeys(userId, btn) {
  const box = document.getElementById("account-validate-result");
  try {
    const res = await withBusy(btn, "Validating...", () =>
      apiJson("/local/keys/validate", {
        method: "POST",
        body: { user_id: userId },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("div", {
        className: "sw-badge sw-badge-solid",
        text: `Key validation for '${res.user_id}' (Profile ${res.profile}) passed: pk/sk and rk/sk are consistent.`,
      })
    );
    showBanner("ok", `Keys for '${res.user_id}' are valid.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: `Validation failed: ${err.message}` }));
    showBanner("err", err.message);
  }
}

export async function handleKeygenSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const userId = document.getElementById("keygen-user-id").value.trim();
  const profile = document.getElementById("keygen-profile").value;
  const box = document.getElementById("keygen-result");

  const runKeygen = async (overwrite) =>
    apiJson("/local/keys/keygen", {
      method: "POST",
      body: { user_id: userId, profile, overwrite, set_active: true },
    });

  try {
    const res = await withBusy(btn, "Generating...", async () => {
      try {
        return await runKeygen(false);
      } catch (err) {
        if (err.status === 409 && err.data && err.data.code === "key_conflict") {
          const ok = window.confirm(
            `Local keys for '${userId}' already exist. Overwrite existing keys (the old keys will be backed up automatically)?`
          );
          if (!ok) return null;
          return await runKeygen(true);
        }
        throw err;
      }
    });
    if (!res) return;
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("p", {
        text: `Keys for '${res.user_id}' (Profile ${res.profile}) saved to ${res.key_dir}.`,
      })
    );
    if (res.backup_dir) {
      box.appendChild(el("p", { className: "hint-text", text: `Old key backup: ${res.backup_dir}` }));
    }
    clearAccountScopedResults();
    await refreshStatus();
    showBanner("ok", `New keys for '${res.user_id}' created.`);
  } catch (err) {
    showBanner("err", err.message);
  }
}

export async function handleDownloadKey(target, btn) {
  const activeObj = getActiveAccountObj();
  if (!activeObj) {
    showBanner("err", "Log in to an account first to export keys.");
    return;
  }
  const userId = activeObj.user_id;
  const needsSecret = target === "secret.key" || target === "keys.zip";
  if (needsSecret) {
    const ok = window.confirm(
      `Downloading '${target}' includes the secret.key for '${userId}'. Keep this file secure and never share it with the server. Continue?`
    );
    if (!ok) return;
  }

  try {
    await withBusy(btn, "Downloading...", async () => {
      await downloadBlob(
        "/local/keys/download",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ user_id: userId, target, confirm_secret: needsSecret }),
        },
        `${userId}_${target}`
      );
      showBanner("ok", `Downloaded ${userId}_${target}.`);
    });
  } catch (err) {
    showBanner("err", err.message);
  }
}

export async function handleExportText(includeSecret, btn) {
  const activeObj = getActiveAccountObj();
  if (!activeObj) {
    showBanner("err", "Log in to an account first to export keys.");
    return;
  }
  const userId = activeObj.user_id;
  if (includeSecret) {
    const ok = window.confirm(
      `You are about to display the secret.key for '${userId}' on screen. Make sure no one else is viewing your screen. Continue?`
    );
    if (!ok) return;
  }

  const box = document.getElementById("export-result");
  try {
    const res = await withBusy(btn, "Loading...", () =>
      apiJson("/local/keys/export", {
        method: "POST",
        body: { user_id: userId, include_secret: includeSecret },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    const order = includeSecret
      ? ["params.json", "secret.key", "public.key", "relin.key"]
      : ["params.json", "public.key", "relin.key"];
    for (const name of order) {
      const content = res.texts[name];
      if (content === undefined) continue;
      const ta = el("textarea", { className: "sw-input sw-tabular", rows: name === "params.json" ? "5" : "3", readonly: "" });
      ta.value = content;
      box.appendChild(
        el("div", { className: "export-block" }, [
          el("div", { className: "export-block-header" }, [
            el("strong", { className: "mono", text: `${res.user_id} / ${name}` }),
            el("button", {
              type: "button",
              className: "sw-btn sw-btn-default sw-btn-sm",
              text: `Copy ${name}`,
              onClick: () => copyText(content, name),
            }),
          ]),
          ta,
        ])
      );
    }
    showBanner("ok", includeSecret ? "All key files including secret.key are shown." : "Public key files shown (secret.key remains hidden).");
  } catch (err) {
    showBanner("err", err.message);
  }
}

export function syncImportModeVisibility() {
  const selected = document.querySelector('input[name="import_mode"]:checked');
  const mode = selected ? selected.value : "files";
  document.getElementById("import-mode-files").classList.toggle("hidden", mode !== "files");
  document.getElementById("import-mode-zip").classList.toggle("hidden", mode !== "zip");
  document.getElementById("import-mode-paste").classList.toggle("hidden", mode !== "paste");
}

export async function handleImportSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const userId = document.getElementById("import-user-id").value.trim();
  const mode = document.querySelector('input[name="import_mode"]:checked').value;
  const box = document.getElementById("import-result");

  try {
    const payload = { user_id: userId, overwrite: false, set_active: true };
    if (mode === "files") {
      const fParams = document.getElementById("imp-file-params").files[0];
      const fSecret = document.getElementById("imp-file-secret").files[0];
      const fPublic = document.getElementById("imp-file-public").files[0];
      const fRelin = document.getElementById("imp-file-relin").files[0];
      if (!fParams || !fSecret || !fPublic || !fRelin) {
        throw new Error("Please select all four files: params.json, secret.key, public.key, and relin.key.");
      }
      payload.texts = {
        "params.json": await fParams.text(),
        "secret.key": await fSecret.text(),
        "public.key": await fPublic.text(),
        "relin.key": await fRelin.text(),
      };
    } else if (mode === "zip") {
      const fZip = document.getElementById("imp-file-zip").files[0];
      if (!fZip) {
        throw new Error("Please select a .zip archive file first.");
      }
      const buf = await fZip.arrayBuffer();
      payload.zip_b64 = arrayBufferToBase64(buf);
    } else {
      const texts = {
        "params.json": document.getElementById("imp-text-params").value,
        "secret.key": document.getElementById("imp-text-secret").value,
        "public.key": document.getElementById("imp-text-public").value,
        "relin.key": document.getElementById("imp-text-relin").value,
      };
      if (Object.values(texts).some((v) => !v.trim())) {
        throw new Error("Please fill in all four key text fields first.");
      }
      payload.texts = texts;
    }

    const res = await withBusy(btn, "Importing...", async () => {
      try {
        return await apiJson("/local/keys/import", { method: "POST", body: payload });
      } catch (err) {
        if (err.status === 409 && err.data && err.data.code === "key_conflict") {
          const ok = window.confirm(
            `Account '${userId}' already has keys. Overwrite with imported keys (old keys will be backed up)?`
          );
          if (!ok) return null;
          payload.overwrite = true;
          return await apiJson("/local/keys/import", { method: "POST", body: payload });
        }
        throw err;
      }
    });
    if (!res) return;

    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("div", {
        className: "sw-badge sw-badge-solid",
        text: `Keys for '${res.user_id}' (Profile ${res.profile}) imported and validated.`,
      })
    );
    clearAccountScopedResults();
    await refreshStatus();
    showBanner("ok", `Keys for '${res.user_id}' imported.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: `Import failed: ${err.message}` }));
    showBanner("err", err.message);
  }
}
