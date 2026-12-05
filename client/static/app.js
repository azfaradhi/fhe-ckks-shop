"use strict";

const state = {
  status: null,
  catalog: null,
  activeTab: "accounts",
};

function el(tag, attrs, children) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "className") {
        node.className = v;
      } else if (k === "text") {
        node.textContent = String(v);
      } else if (k.startsWith("data-")) {
        node.setAttribute(k, String(v));
      } else if (k === "onClick") {
        node.addEventListener("click", v);
      } else {
        node.setAttribute(k, String(v));
      }
    }
  }
  if (Array.isArray(children)) {
    for (const child of children) {
      if (child === null || child === undefined) continue;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    }
  }
  return node;
}

function clearNode(node) {
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

function showBanner(kind, message) {
  const banner = document.getElementById("global-banner");
  const text = document.getElementById("global-banner-text");
  banner.className = `banner banner-${kind}`;
  text.textContent = message;
}

function hideBanner() {
  const banner = document.getElementById("global-banner");
  banner.className = "banner hidden";
}

function formatNumber(val) {
  if (typeof val !== "number" || !Number.isFinite(val)) {
    return "-";
  }
  return val.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

async function copyText(text, label) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.className = "hidden";
      document.body.appendChild(ta);
      ta.className = "";
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    showBanner("ok", `${label || "Teks"} berhasil disalin ke clipboard.`);
  } catch (_err) {
    showBanner("err", "Gagal menyalin ke clipboard browser.");
  }
}

async function apiJson(path, options) {
  const opts = Object.assign({ headers: {} }, options || {});
  if (opts.body && typeof opts.body !== "string") {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(path, opts);
  let data = null;
  try {
    data = await resp.json();
  } catch (_err) {
    data = { error: `HTTP ${resp.status}` };
  }
  if (!resp.ok) {
    const err = new Error(data.error || `Permintaan gagal (${resp.status})`);
    err.status = resp.status;
    err.data = data;
    throw err;
  }
  return data;
}

async function withBusy(control, loadingLabel, fn) {
  const prevText = control ? control.textContent : "";
  if (control) {
    control.disabled = true;
    if (loadingLabel) control.textContent = loadingLabel;
  }
  try {
    return await fn();
  } finally {
    if (control) {
      control.disabled = false;
      if (loadingLabel) control.textContent = prevText;
    }
  }
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  const chunkSize = 0x8000;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const slice = bytes.subarray(i, i + chunkSize);
    binary += String.fromCharCode.apply(null, slice);
  }
  return btoa(binary);
}

// Uniform side-by-side Ciphertext <-> Decrypted/Input value component.
function renderCipherPair(opts) {
  const ctB64 = opts.ct_b64 || "";
  const snippet = opts.snippet || ctB64;
  const charCount = ctB64.length;

  const leftCol = el("div", { className: "cipher-col" }, [
    el("span", { className: "cipher-col-label", text: opts.leftLabel || "Ciphertext Base64" }),
    el("code", { className: "cipher-snippet", text: snippet }),
    el("span", { className: "raw-value-line", text: `Panjang: ${charCount.toLocaleString("en-US")} karakter` }),
    el("div", { className: "btn-group" }, [
      el("button", {
        type: "button",
        text: "Salin Base64 Lengkap",
        onClick: () => copyText(ctB64, opts.title || "Ciphertext Base64"),
      }),
    ]),
  ]);

  const rightChildren = [
    el("span", { className: "cipher-col-label", text: opts.rightLabel || "Hasil Dekripsi (Klien)" }),
  ];

  if (opts.errorText) {
    rightChildren.push(el("div", { className: "row-warning", text: opts.errorText }));
  } else if (opts.displayLines && opts.displayLines.length > 0) {
    for (const line of opts.displayLines) {
      rightChildren.push(el("div", { className: line.strong ? "decrypted-value" : "raw-value-line", text: line.text }));
    }
  } else if (typeof opts.rawValue === "number") {
    rightChildren.push(el("div", { className: "decrypted-value", text: formatNumber(opts.rawValue) }));
    rightChildren.push(el("div", { className: "raw-value-line", text: `raw_value: ${String(opts.rawValue)}` }));
  }

  if (opts.warnings && opts.warnings.length > 0) {
    rightChildren.push(
      el("div", {
        className: "row-warning",
        text: `Peringatan pemulihan: ${opts.warnings.join("; ")}`,
      })
    );
  }

  if (opts.isNegative === true) {
    rightChildren.push(
      el("div", {
        className: "negative-alert",
        text: "Saldo tidak mencukupi (saldo negatif)",
      })
    );
  }

  const rightCol = el("div", { className: "cipher-col" }, rightChildren);
  return el("div", { className: "cipher-pair" }, [
    el("div", { className: "cipher-pair-title", text: opts.title || "Nilai Terenkripsi" }),
    leftCol,
    rightCol,
  ]);
}

function getAccountsList() {
  return (state.status && state.status.accounts && state.status.accounts.accounts) || [];
}

function getActiveAccountObj() {
  const activeId = state.status && state.status.accounts && state.status.accounts.active_user_id;
  if (!activeId) return null;
  return getAccountsList().find((a) => a.user_id === activeId) || null;
}

function populateProfileSelect(selectEl, preserveValue) {
  const prev = preserveValue ? selectEl.value : "";
  clearNode(selectEl);
  const profiles = (state.status && state.status.profiles) || {};
  for (const name of Object.keys(profiles).sort()) {
    const p = profiles[name];
    const label = `Profil ${name} (N=${p.poly_modulus_degree}, delta=2^${p.scale_bits}, slots=${p.slot_count})`;
    selectEl.appendChild(el("option", { value: name, text: label }));
  }
  if (prev && profiles[prev]) {
    selectEl.value = prev;
  }
}

function clearAccountScopedResults() {
  for (const id of ["balance-result", "topup-result", "transact-result", "transactions-result"]) {
    const box = document.getElementById(id);
    clearNode(box);
    box.classList.add("hidden");
  }
}

function renderStatusAndAccounts() {
  const st = state.status;
  if (!st) return;

  const badge = document.getElementById("server-status-badge");
  if (st.server_reachable) {
    badge.className = "badge badge-ok";
    badge.textContent = "Terhubung";
  } else {
    badge.className = "badge badge-err";
    badge.textContent = "Server tidak dapat dihubungi";
  }
  document.getElementById("server-url-text").textContent = st.server_url || "-";

  const accounts = getAccountsList();
  const activeObj = getActiveAccountObj();
  const activeLabel = document.getElementById("active-account-label");
  const profileBadge = document.getElementById("active-profile-badge");

  if (activeObj) {
    activeLabel.textContent = activeObj.user_id;
    profileBadge.textContent = `Profil ${activeObj.profile}`;
    profileBadge.classList.remove("hidden");
  } else {
    activeLabel.textContent = "Belum ada";
    profileBadge.classList.add("hidden");
  }

  // Quick account switcher in top bar
  const quickSelect = document.getElementById("quick-account-select");
  clearNode(quickSelect);
  if (accounts.length === 0) {
    quickSelect.appendChild(el("option", { value: "", text: "(Belum ada akun)" }));
    quickSelect.disabled = true;
  } else {
    quickSelect.disabled = false;
    if (!activeObj) {
      quickSelect.appendChild(el("option", { value: "", text: "-- Pilih akun --" }));
    }
    for (const acc of accounts) {
      quickSelect.appendChild(
        el("option", {
          value: acc.user_id,
          text: `${acc.user_id} (Profil ${acc.profile})`,
        })
      );
    }
    if (activeObj) {
      quickSelect.value = activeObj.user_id;
    }
  }

  // Profile dropdowns
  populateProfileSelect(document.getElementById("keygen-profile"), true);
  populateProfileSelect(document.getElementById("activate-profile"), true);

  // Account datalist and export/inspect selectors
  const datalist = document.getElementById("local-accounts-datalist");
  const exportSelect = document.getElementById("export-user-select");
  const inspectSelect = document.getElementById("inspect-user-select");
  const prevExport = exportSelect.value;
  const prevInspect = inspectSelect.value;

  clearNode(datalist);
  clearNode(exportSelect);
  clearNode(inspectSelect);

  if (accounts.length === 0) {
    exportSelect.appendChild(el("option", { value: "", text: "(Belum ada akun)" }));
    inspectSelect.appendChild(el("option", { value: "", text: "(Belum ada akun)" }));
  } else {
    for (const acc of accounts) {
      datalist.appendChild(el("option", { value: acc.user_id }));
      exportSelect.appendChild(el("option", { value: acc.user_id, text: `${acc.user_id} (Profil ${acc.profile})` }));
      inspectSelect.appendChild(el("option", { value: acc.user_id, text: `${acc.user_id} (Profil ${acc.profile})` }));
    }
    exportSelect.value = accounts.some((a) => a.user_id === prevExport)
      ? prevExport
      : (activeObj ? activeObj.user_id : accounts[0].user_id);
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
        el("td", { colspan: "6", text: "Belum ada akun lokal. Bangkitkan kunci baru atau impor kunci lama." }),
      ])
    );
  } else {
    for (const acc of accounts) {
      const btnUse = el("button", {
        type: "button",
        text: acc.is_active ? "Aktif" : "Pilih Aktif",
        disabled: acc.is_active,
        onClick: () => handleUseAccount(acc.user_id, btnUse),
      });
      const btnVal = el("button", {
        type: "button",
        text: "Validasi Kunci",
        onClick: () => handleValidateKeys(acc.user_id, btnVal),
      });
      tbody.appendChild(
        el("tr", null, [
          el("td", { className: "mono", text: acc.user_id }),
          el("td", { text: `Profil ${acc.profile}` }),
          el("td", { className: "mono", text: acc.key_dir }),
          el("td", { text: acc.activated ? "Teraktivasi" : "Belum aktivasi" }),
          el("td", null, [
            el("span", {
              className: acc.is_active ? "badge badge-ok" : "badge badge-neutral",
              text: acc.is_active ? "Aktif" : "Tidak aktif",
            }),
          ]),
          el("td", null, [el("div", { className: "btn-group" }, [btnUse, btnVal])]),
        ])
      );
    }
  }

  updateActivateKeyNote();
}

function updateActivateKeyNote() {
  const input = document.getElementById("activate-user-id");
  const profileSelect = document.getElementById("activate-profile");
  const note = document.getElementById("activate-key-note");
  const uid = input.value.trim();
  if (!uid) {
    note.textContent = "Masukkan User ID untuk memeriksa ketersediaan kunci lokal.";
    profileSelect.disabled = false;
    return;
  }
  const existing = getAccountsList().find((a) => a.user_id === uid);
  if (existing) {
    profileSelect.value = existing.profile;
    profileSelect.disabled = true;
    note.textContent = `Kunci lokal untuk '${uid}' sudah tersedia (Profil ${existing.profile}). Aktivasi akan memakai kunci tersebut.`;
  } else {
    profileSelect.disabled = false;
    note.textContent = `Belum ada kunci lokal untuk '${uid}'. Kunci baru akan dibangkitkan otomatis sesuai profil yang dipilih.`;
  }
}

async function refreshStatus() {
  try {
    state.status = await apiJson("/local/status");
    renderStatusAndAccounts();
    if (!state.status.server_reachable && state.status.server_error) {
      showBanner("info", `Mode lokal: ${state.status.server_error}`);
    }
  } catch (err) {
    showBanner("err", `Gagal memuat status klien lokal: ${err.message}`);
  }
}

async function loadCatalog() {
  const prodSelect = document.getElementById("transact-product");
  const discSelect = document.getElementById("transact-discount");
  try {
    state.catalog = await apiJson("/local/catalog");
    clearNode(prodSelect);
    for (const p of state.catalog.products || []) {
      prodSelect.appendChild(
        el("option", {
          value: p.product_id,
          text: `${p.product_id} — ${p.name} — Rp ${formatNumber(Number(p.price))}`,
        })
      );
    }
    clearNode(discSelect);
    discSelect.appendChild(el("option", { value: "", text: "Tanpa Diskon" }));
    for (const d of state.catalog.discounts || []) {
      const parts = [];
      if (d.percent) parts.push(`${Math.round(Number(d.percent) * 100)}%`);
      if (d.fixed) parts.push(`potongan ${formatNumber(Number(d.fixed))}`);
      const desc = parts.length > 0 ? ` (${parts.join(" + ")})` : "";
      discSelect.appendChild(
        el("option", {
          value: d.code,
          text: `${d.code}${desc}`,
        })
      );
    }
  } catch (err) {
    clearNode(prodSelect);
    prodSelect.appendChild(el("option", { value: "", text: "(Katalog tidak tersedia — server tidak terjangkau)" }));
    clearNode(discSelect);
    discSelect.appendChild(el("option", { value: "", text: "Tanpa Diskon" }));
    if (state.activeTab === "transact") {
      showBanner("err", err.message);
    }
  }
}

async function handleUseAccount(userId, btn) {
  if (!userId) return;
  try {
    await withBusy(btn, "Memilih...", async () => {
      await apiJson("/local/accounts/use", {
        method: "POST",
        body: { user_id: userId },
      });
      clearAccountScopedResults();
      await refreshStatus();
      showBanner("ok", `Akun aktif diganti ke '${userId}'.`);
    });
  } catch (err) {
    showBanner("err", err.message);
  }
}

async function handleValidateKeys(userId, btn) {
  const box = document.getElementById("account-validate-result");
  try {
    const res = await withBusy(btn, "Memvalidasi...", () =>
      apiJson("/local/keys/validate", {
        method: "POST",
        body: { user_id: userId },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("div", {
        className: "badge badge-ok",
        text: `Validasi kunci '${res.user_id}' (Profil ${res.profile}) berhasil: pk/sk dan rk/sk konsisten.`,
      })
    );
    showBanner("ok", `Kunci akun '${res.user_id}' valid.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: `Validasi gagal: ${err.message}` }));
    showBanner("err", err.message);
  }
}

async function handleKeygenSubmit(ev) {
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
    const res = await withBusy(btn, "Membangkitkan...", async () => {
      try {
        return await runKeygen(false);
      } catch (err) {
        if (err.status === 409 && err.data && err.data.code === "key_conflict") {
          const ok = window.confirm(
            `Kunci lokal untuk '${userId}' sudah ada. Timpa kunci lama (kunci lama akan dicadangkan otomatis)?`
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
        text: `Kunci untuk '${res.user_id}' (Profil ${res.profile}) disimpan di ${res.key_dir}.`,
      })
    );
    if (res.backup_dir) {
      box.appendChild(el("p", { className: "hint-text", text: `Cadangan kunci lama: ${res.backup_dir}` }));
    }
    clearAccountScopedResults();
    await refreshStatus();
    showBanner("ok", `Kunci baru untuk '${res.user_id}' berhasil dibangkitkan.`);
  } catch (err) {
    showBanner("err", err.message);
  }
}

async function handleDownloadKey(target, btn) {
  const userId = document.getElementById("export-user-select").value;
  if (!userId) {
    showBanner("err", "Pilih akun terlebih dahulu untuk mengekspor kunci.");
    return;
  }
  const needsSecret = target === "secret.key" || target === "keys.zip";
  if (needsSecret) {
    const ok = window.confirm(
      `Unduhan '${target}' memuat secret.key akun '${userId}'. Pastikan berkas disimpan aman dan tidak dibagikan ke server. Lanjutkan?`
    );
    if (!ok) return;
  }

  try {
    await withBusy(btn, "Mengunduh...", async () => {
      const resp = await fetch("/local/keys/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId, target, confirm_secret: needsSecret }),
      });
      if (!resp.ok) {
        let errMsg = `Gagal mengunduh (${resp.status})`;
        try {
          const j = await resp.json();
          if (j.error) errMsg = j.error;
        } catch (_e) {}
        throw new Error(errMsg);
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${userId}_${target}`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showBanner("ok", `Berkas ${userId}_${target} berhasil diunduh.`);
    });
  } catch (err) {
    showBanner("err", err.message);
  }
}

async function handleExportText(includeSecret, btn) {
  const userId = document.getElementById("export-user-select").value;
  if (!userId) {
    showBanner("err", "Pilih akun terlebih dahulu.");
    return;
  }
  if (includeSecret) {
    const ok = window.confirm(
      `Anda akan menampilkan secret.key akun '${userId}' di layar. Pastikan tidak ada pihak lain yang melihat layar Anda. Lanjutkan?`
    );
    if (!ok) return;
  }

  const box = document.getElementById("export-result");
  try {
    const res = await withBusy(btn, "Memuat...", () =>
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
      const ta = el("textarea", { rows: name === "params.json" ? "5" : "3", readonly: "" });
      ta.value = content;
      box.appendChild(
        el("div", { className: "export-block" }, [
          el("div", { className: "export-block-header" }, [
            el("strong", { className: "mono", text: `${res.user_id} / ${name}` }),
            el("button", {
              type: "button",
              text: `Salin ${name}`,
              onClick: () => copyText(content, name),
            }),
          ]),
          ta,
        ])
      );
    }
    showBanner("ok", includeSecret ? "Seluruh berkas kunci termasuk secret.key ditampilkan." : "Berkas publik ditampilkan (secret.key tetap tersembunyi).");
  } catch (err) {
    showBanner("err", err.message);
  }
}

function syncImportModeVisibility() {
  const selected = document.querySelector('input[name="import_mode"]:checked');
  const mode = selected ? selected.value : "files";
  document.getElementById("import-mode-files").classList.toggle("hidden", mode !== "files");
  document.getElementById("import-mode-zip").classList.toggle("hidden", mode !== "zip");
  document.getElementById("import-mode-paste").classList.toggle("hidden", mode !== "paste");
}

async function handleImportSubmit(ev) {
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
        throw new Error("Harap pilih keempat berkas: params.json, secret.key, public.key, dan relin.key.");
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
        throw new Error("Harap pilih berkas arsip .zip terlebih dahulu.");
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
        throw new Error("Harap isi keempat kolom teks kunci terlebih dahulu.");
      }
      payload.texts = texts;
    }

    const res = await withBusy(btn, "Mengimpor...", async () => {
      try {
        return await apiJson("/local/keys/import", { method: "POST", body: payload });
      } catch (err) {
        if (err.status === 409 && err.data && err.data.code === "key_conflict") {
          const ok = window.confirm(
            `Akun lokal '${userId}' sudah memiliki kunci. Timpa dengan kunci hasil impor (kunci lama akan dicadangkan)?`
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
        className: "badge badge-ok",
        text: `Impor kunci '${res.user_id}' (Profil ${res.profile}) berhasil dan tervalidasi secara kriptografis.`,
      })
    );
    clearAccountScopedResults();
    await refreshStatus();
    showBanner("ok", `Kunci untuk '${res.user_id}' berhasil diimpor.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: `Impor gagal: ${err.message}` }));
    showBanner("err", err.message);
  }
}

async function handleActivateSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const userId = document.getElementById("activate-user-id").value.trim();
  const existing = getAccountsList().find((a) => a.user_id === userId);
  const profile = existing ? existing.profile : document.getElementById("activate-profile").value;
  const box = document.getElementById("activate-result");

  try {
    const res = await withBusy(btn, "Mengaktifkan...", () =>
      apiJson("/local/activate", {
        method: "POST",
        body: { user_id: userId, profile },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("p", {
        text: `Status: ${res.status} | Akun: ${res.user_id} | Profil: ${res.profile}`,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Saldo Awal Terenkripsi (Activate)",
        ct_b64: res.balance.ct_b64,
        snippet: res.balance.snippet,
        rawValue: res.balance.raw_value,
        isNegative: res.balance.is_negative,
      })
    );
    clearAccountScopedResults();
    await refreshStatus();
    showBanner("ok", `Akun '${res.user_id}' berhasil diaktifkan.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

async function handleCheckBalance(btn) {
  const box = document.getElementById("balance-result");
  try {
    const res = await withBusy(btn, "Memeriksa...", () => apiJson("/local/balance"));
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("p", {
        className: "hint-text",
        text: `Akun: ${res.user_id} | Profil: ${res.profile}`,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Saldo Terkini (CheckBalance)",
        ct_b64: res.balance.ct_b64,
        snippet: res.balance.snippet,
        rawValue: res.balance.raw_value,
        isNegative: res.balance.is_negative,
      })
    );
    showBanner("ok", `Saldo akun '${res.user_id}' berhasil didekripsi.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

async function handleTopupSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const amountVal = Number(document.getElementById("topup-amount").value);
  const box = document.getElementById("topup-result");
  if (!Number.isFinite(amountVal) || amountVal <= 0) {
    showBanner("err", "Nominal topup harus berupa angka lebih besar dari 0.");
    return;
  }

  try {
    const res = await withBusy(btn, "Memproses Topup...", () =>
      apiJson("/local/topup", {
        method: "POST",
        body: { amount: amountVal },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      renderCipherPair({
        title: "Nominal Topup Dikirim (amount_ct)",
        ct_b64: res.amount_ct.ct_b64,
        snippet: res.amount_ct.snippet,
        rightLabel: "Masukan Klien (Sebelum Enkripsi)",
        displayLines: [
          { strong: true, text: formatNumber(res.amount) },
          { strong: false, text: `input: ${String(res.amount)}` },
        ],
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Saldo Baru Setelah Topup",
        ct_b64: res.balance.ct_b64,
        snippet: res.balance.snippet,
        rawValue: res.balance.raw_value,
        isNegative: res.balance.is_negative,
      })
    );
    showBanner("ok", `Topup untuk '${res.user_id}' berhasil diproses.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

async function handleTransactSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const productId = document.getElementById("transact-product").value;
  const qtyVal = Number(document.getElementById("transact-quantity").value);
  const discountRaw = document.getElementById("transact-discount").value;
  const discountCode = discountRaw ? discountRaw : null;
  const box = document.getElementById("transact-result");

  if (!productId) {
    showBanner("err", "Pilih produk terlebih dahulu (muat ulang katalog jika kosong).");
    return;
  }
  if (!Number.isFinite(qtyVal) || qtyVal <= 0) {
    showBanner("err", "Kuantitas harus berupa angka lebih besar dari 0.");
    return;
  }

  try {
    const res = await withBusy(btn, "Memproses Transaksi...", () =>
      apiJson("/local/transact", {
        method: "POST",
        body: { product_id: productId, quantity: qtyVal, discount_code: discountCode },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("p", {
        className: "mono",
        text: `ID Transaksi: ${res.transaction_id} | Produk: ${res.product_id} (${res.product_name}) | Diskon: ${res.discount_code || "Tanpa Diskon"}`,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Kuantitas Dikirim (quantity_ct)",
        ct_b64: res.quantity_ct.ct_b64,
        snippet: res.quantity_ct.snippet,
        rightLabel: "Masukan Klien (Sebelum Enkripsi)",
        displayLines: [
          { strong: true, text: String(res.quantity) },
          { strong: false, text: `input: ${String(res.quantity)}` },
        ],
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Metadata Dikirim (metadata_ct)",
        ct_b64: res.metadata_ct.ct_b64,
        snippet: res.metadata_ct.snippet,
        rightLabel: "Vektor Masukan Klien",
        displayLines: [
          { strong: false, text: `Produk: ${res.product_id} (${res.product_name})` },
          { strong: false, text: `Kuantitas: ${String(res.quantity)}` },
          { strong: false, text: `Diskon: ${res.discount_code || "Tanpa Diskon (0)"}` },
        ],
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Tagihan (bill_ct)",
        ct_b64: res.bill.ct_b64,
        snippet: res.bill.snippet,
        rawValue: res.bill.raw_value,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Saldo Terbaru (balance_ct)",
        ct_b64: res.balance.ct_b64,
        snippet: res.balance.snippet,
        rawValue: res.balance.raw_value,
        isNegative: res.balance.is_negative,
      })
    );
    showBanner("ok", `Transaksi ${res.transaction_id} berhasil.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

async function handleLoadTransactions(btn) {
  const box = document.getElementById("transactions-result");
  try {
    const res = await withBusy(btn, "Memuat Riwayat...", () => apiJson("/local/transactions"));
    clearNode(box);
    box.classList.remove("hidden");

    if (!res.transactions || res.transactions.length === 0) {
      box.appendChild(el("p", { text: "Belum ada riwayat transaksi untuk akun ini." }));
      return;
    }

    box.appendChild(
      el("p", {
        className: "hint-text",
        text: `Menampilkan ${res.count} transaksi akun '${res.user_id}' (berurutan dari terlama).`,
      })
    );

    for (const tx of res.transactions) {
      const meta = tx.metadata;
      const metaLines = [];
      if (meta.recovery_ok) {
        metaLines.push({
          strong: true,
          text: `${meta.product_name || "-"} (${meta.product_id || "-"})`,
        });
        metaLines.push({
          strong: false,
          text: `Kuantitas: ${meta.quantity_rounded !== null ? meta.quantity_rounded : formatNumber(meta.quantity)} (mentah: ${String(meta.quantity)})`,
        });
        metaLines.push({
          strong: false,
          text: `Diskon: ${meta.discount_code || "Tanpa Diskon"}`,
        });
      } else {
        metaLines.push({
          strong: false,
          text: `raw_slots: ${JSON.stringify(meta.raw_slots || [])}`,
        });
      }

      const metaPair = renderCipherPair({
        title: "Metadata Transaksi (metadata_ct)",
        ct_b64: meta.ct_b64,
        snippet: meta.snippet,
        displayLines: metaLines,
        warnings: meta.recovery_ok ? [] : (meta.warnings || ["Pemulihan metadata gagal"]),
      });

      const billPair = renderCipherPair({
        title: "Tagihan (bill_ct)",
        ct_b64: tx.bill.ct_b64,
        snippet: tx.bill.snippet,
        rawValue: tx.bill.ok ? tx.bill.raw_value : undefined,
        errorText: tx.bill.ok ? null : (tx.bill.error || "Gagal mendekripsi bill_ct"),
      });

      box.appendChild(
        el("div", { className: "tx-card" }, [
          el("div", { className: "tx-card-header" }, [
            el("span", { className: "mono", text: `ID: ${tx.transaction_id}` }),
            el("span", { text: `Waktu: ${tx.created_at || "-"}` }),
          ]),
          metaPair,
          billPair,
        ])
      );
    }
    showBanner("ok", `Riwayat transaksi (${res.count} baris) berhasil dimuat.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

async function handleInspectDecryptSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const userId = document.getElementById("inspect-user-select").value;
  const ctB64 = document.getElementById("inspect-ct-b64").value.trim();
  const slots = Number(document.getElementById("inspect-slots").value) || 3;
  const box = document.getElementById("inspect-decrypt-result");

  if (!userId) {
    showBanner("err", "Pilih akun pemilik kunci terlebih dahulu.");
    return;
  }

  try {
    const res = await withBusy(btn, "Mendekripsi...", () =>
      apiJson("/local/inspect/decrypt", {
        method: "POST",
        body: { user_id: userId, ct_b64: ctB64, slots },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    if (res.decrypted) {
      box.appendChild(
        renderCipherPair({
          title: `Hasil Dekripsi Lintas Kunci (${res.user_id} / Profil ${res.profile})`,
          ct_b64: ctB64,
          snippet: res.ct_snippet,
          displayLines: [
            { strong: true, text: `Slot 0: ${String(res.scalar)}` },
            { strong: false, text: `Slots [0..${res.slots.length - 1}]: ${JSON.stringify(res.slots)}` },
          ],
        })
      );
    } else {
      box.appendChild(
        el("div", {
          className: "negative-alert",
          text: `Dekripsi gagal dengan kunci '${res.user_id}' (Profil ${res.profile}): ${res.error}`,
        })
      );
    }
    await loadRawLog();
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

async function loadRawLog() {
  const filterMode = document.getElementById("raw-log-filter").value;
  const activeObj = getActiveAccountObj();
  const tbody = document.getElementById("raw-log-tbody");
  if (filterMode === "active" && !activeObj) {
    clearNode(tbody);
    tbody.appendChild(
      el("tr", null, [
        el("td", {
          colspan: "8",
          text: "Belum ada akun aktif. Pilih akun aktif atau ganti filter ke 'Semua Akun'.",
        }),
      ])
    );
    return;
  }

  let url = "/local/raw-log?limit=100";
  if (filterMode === "active" && activeObj) {
    url += `&user_id=${encodeURIComponent(activeObj.user_id)}`;
  }

  try {
    const res = await apiJson(url);
    clearNode(tbody);
    if (!res.entries || res.entries.length === 0) {
      tbody.appendChild(
        el("tr", null, [el("td", { colspan: "8", text: "Belum ada catatan dekripsi mentah." })])
      );
      return;
    }
    const entries = [...res.entries].reverse();
    for (const item of entries) {
      const rawText = item.raw_value !== null && item.raw_value !== undefined
        ? String(item.raw_value)
        : (item.raw_slots ? JSON.stringify(item.raw_slots) : "-");
      const negText = item.is_negative === true ? "YA" : (item.is_negative === false ? "Tidak" : "-");
      const warnText = (item.recovery_warnings && item.recovery_warnings.length > 0)
        ? item.recovery_warnings.join("; ")
        : "-";
      tbody.appendChild(
        el("tr", null, [
          el("td", { className: "mono", text: item.timestamp || "-" }),
          el("td", { className: "mono", text: item.user_id || "-" }),
          el("td", { text: item.profile || "-" }),
          el("td", { className: "mono", text: item.operation || "-" }),
          el("td", { className: "mono", text: item.transaction_id || "-" }),
          el("td", { className: "mono", text: rawText }),
          el("td", { text: negText }),
          el("td", { text: warnText }),
        ])
      );
    }
  } catch (err) {
    showBanner("err", `Gagal memuat raw log: ${err.message}`);
  }
}

async function handleDownloadRawLog(btn) {
  try {
    await withBusy(btn, "Mengunduh...", async () => {
      const resp = await fetch("/local/raw-log/download");
      if (!resp.ok) throw new Error(`Gagal mengunduh raw log (${resp.status})`);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "raw_decryptions.jsonl";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showBanner("ok", "raw_decryptions.jsonl berhasil diunduh.");
    });
  } catch (err) {
    showBanner("err", err.message);
  }
}

function switchTab(tabName) {
  state.activeTab = tabName;
  for (const btn of document.querySelectorAll(".tab-btn")) {
    btn.classList.toggle("active", btn.getAttribute("data-tab") === tabName);
  }
  for (const panel of document.querySelectorAll(".tab-panel")) {
    panel.classList.toggle("hidden", panel.getAttribute("data-panel") !== tabName);
  }
  if (tabName === "transact" && !state.catalog) {
    loadCatalog();
  }
  if (tabName === "inspect") {
    loadRawLog();
  }
}

function bindEvents() {
  for (const btn of document.querySelectorAll(".tab-btn")) {
    btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
  }

  document.getElementById("btn-close-banner").addEventListener("click", hideBanner);
  document.getElementById("btn-refresh-status").addEventListener("click", (e) =>
    withBusy(e.currentTarget, "Menyegarkan...", async () => {
      await refreshStatus();
      await loadCatalog();
    })
  );
  document.getElementById("btn-refresh-accounts").addEventListener("click", (e) =>
    withBusy(e.currentTarget, "Memuat...", refreshStatus)
  );
  document.getElementById("quick-account-select").addEventListener("change", (e) => {
    const uid = e.target.value;
    if (uid) handleUseAccount(uid, null);
  });

  document.getElementById("form-keygen").addEventListener("submit", handleKeygenSubmit);
  for (const btn of document.querySelectorAll('[data-action="download-key"]')) {
    btn.addEventListener("click", (e) =>
      handleDownloadKey(e.currentTarget.getAttribute("data-target"), e.currentTarget)
    );
  }
  document.getElementById("btn-show-public-keys").addEventListener("click", (e) =>
    handleExportText(false, e.currentTarget)
  );
  document.getElementById("btn-show-secret-key").addEventListener("click", (e) =>
    handleExportText(true, e.currentTarget)
  );

  for (const radio of document.querySelectorAll('input[name="import_mode"]')) {
    radio.addEventListener("change", syncImportModeVisibility);
  }
  document.getElementById("form-import").addEventListener("submit", handleImportSubmit);

  document.getElementById("activate-user-id").addEventListener("input", updateActivateKeyNote);
  document.getElementById("form-activate").addEventListener("submit", handleActivateSubmit);
  document.getElementById("btn-goto-import").addEventListener("click", () => {
    switchTab("accounts");
    document.getElementById("import-user-id").focus();
  });

  document.getElementById("btn-check-balance").addEventListener("click", (e) =>
    handleCheckBalance(e.currentTarget)
  );
  document.getElementById("form-topup").addEventListener("submit", handleTopupSubmit);

  document.getElementById("btn-reload-catalog").addEventListener("click", (e) =>
    withBusy(e.currentTarget, "Memuat...", loadCatalog)
  );
  document.getElementById("form-transact").addEventListener("submit", handleTransactSubmit);

  document.getElementById("btn-load-transactions").addEventListener("click", (e) =>
    handleLoadTransactions(e.currentTarget)
  );

  document.getElementById("form-inspect-decrypt").addEventListener("submit", handleInspectDecryptSubmit);
  document.getElementById("raw-log-filter").addEventListener("change", loadRawLog);
  document.getElementById("btn-refresh-raw-log").addEventListener("click", (e) =>
    withBusy(e.currentTarget, "Memuat...", loadRawLog)
  );
  document.getElementById("btn-download-raw-log").addEventListener("click", (e) =>
    handleDownloadRawLog(e.currentTarget)
  );
}

async function init() {
  bindEvents();
  syncImportModeVisibility();
  await refreshStatus();
  await loadCatalog();
}

document.addEventListener("DOMContentLoaded", init);
