import { apiJson, downloadBlob } from "./api.js";
import { clearNode, el, renderCipherPair, showBanner, withBusy } from "./dom.js";
import { getActiveAccountObj } from "./state.js";

export async function handleInspectDecryptSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const userId = document.getElementById("inspect-user-select").value;
  const ctB64 = document.getElementById("inspect-ct-b64").value.trim();
  const slots = Number(document.getElementById("inspect-slots").value) || 3;
  const box = document.getElementById("inspect-decrypt-result");

  if (!userId) {
    showBanner("err", "Select a key account first.");
    return;
  }

  try {
    const res = await withBusy(btn, "Decrypting...", () =>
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
          title: `Decryption Result (${res.user_id} / Profile ${res.profile})`,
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
          text: `Decryption failed with key '${res.user_id}' (Profile ${res.profile}): ${res.error}`,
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

export async function loadRawLog() {
  const filterMode = document.getElementById("raw-log-filter").value;
  const activeObj = getActiveAccountObj();
  const tbody = document.getElementById("raw-log-tbody");
  if (filterMode === "active" && !activeObj) {
    clearNode(tbody);
    tbody.appendChild(
      el("tr", null, [
        el("td", {
          colspan: "8",
          text: "No active account. Select an active account or switch the filter to 'All Accounts'.",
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
        el("tr", null, [el("td", { colspan: "8", text: "No decryption logs yet." })])
      );
      return;
    }
    const entries = [...res.entries].reverse();
    for (const item of entries) {
      const rawText = item.raw_value !== null && item.raw_value !== undefined
        ? String(item.raw_value)
        : (item.raw_slots ? JSON.stringify(item.raw_slots) : "-");
      const negText = item.is_negative === true ? "Yes" : (item.is_negative === false ? "No" : "-");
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
    showBanner("err", `Failed to load decryption log: ${err.message}`);
  }
}

export async function handleDownloadRawLog(btn) {
  try {
    await withBusy(btn, "Downloading...", async () => {
      await downloadBlob("/local/raw-log/download", undefined, "raw_decryptions.jsonl");
      showBanner("ok", "Decryption log downloaded.");
    });
  } catch (err) {
    showBanner("err", err.message);
  }
}
