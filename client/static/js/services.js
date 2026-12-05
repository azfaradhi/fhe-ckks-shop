import { refreshStatus } from "./accounts.js";
import { apiJson } from "./api.js";
import { clearNode, el, formatNumber, renderCipherPair, showBanner, withBusy } from "./dom.js";
import { clearAccountScopedResults, getAccountsList } from "./state.js";

export async function handleActivateSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const userId = document.getElementById("activate-user-id").value.trim();
  const existing = getAccountsList().find((a) => a.user_id === userId);
  const profile = existing ? existing.profile : document.getElementById("activate-profile").value;
  const box = document.getElementById("activate-result");

  try {
    const res = await withBusy(btn, "Activating...", () =>
      apiJson("/local/activate", {
        method: "POST",
        body: { user_id: userId, profile },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("p", {
        text: `Status: ${res.status} | Account: ${res.user_id} | Profile: ${res.profile}`,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Initial Encrypted Balance",
        ct_b64: res.balance.ct_b64,
        snippet: res.balance.snippet,
        rawValue: res.balance.raw_value,
        isNegative: res.balance.is_negative,
      })
    );
    clearAccountScopedResults();
    await refreshStatus();
    showBanner("ok", `Account '${res.user_id}' activated.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

export async function handleCheckBalance(btn) {
  const box = document.getElementById("balance-result");
  try {
    const res = await withBusy(btn, "Checking...", () => apiJson("/local/balance"));
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      el("p", {
        className: "hint-text",
        text: `Account: ${res.user_id} | Profile: ${res.profile}`,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Current Balance",
        ct_b64: res.balance.ct_b64,
        snippet: res.balance.snippet,
        rawValue: res.balance.raw_value,
        isNegative: res.balance.is_negative,
      })
    );
    showBanner("ok", `Balance for '${res.user_id}' decrypted.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

function countSignificantBefore(str, pos) {
  let count = 0;
  let seenComma = false;
  for (let i = 0; i < Math.min(pos, str.length); i++) {
    const ch = str[i];
    if (ch >= "0" && ch <= "9") {
      count += 1;
    } else if (ch === "," && !seenComma) {
      seenComma = true;
      count += 1;
    }
  }
  return count;
}

function findCursorPos(formatted, targetCount) {
  if (targetCount <= 0) return 0;
  let seen = 0;
  for (let i = 0; i < formatted.length; i++) {
    const ch = formatted[i];
    if ((ch >= "0" && ch <= "9") || ch === ",") {
      seen += 1;
      if (seen === targetCount) {
        return i + 1;
      }
    }
  }
  return formatted.length;
}

export function formatTopupDisplay(raw) {
  let cleaned = "";
  let hasComma = false;
  for (const ch of String(raw || "")) {
    if (ch >= "0" && ch <= "9") {
      cleaned += ch;
    } else if (ch === "," && !hasComma) {
      hasComma = true;
      cleaned += ch;
    }
  }
  if (!cleaned) return "";
  const commaIdx = cleaned.indexOf(",");
  let intPart = commaIdx === -1 ? cleaned : cleaned.slice(0, commaIdx);
  const decPart = commaIdx === -1 ? "" : cleaned.slice(commaIdx + 1);
  if (intPart.length > 1) {
    intPart = intPart.replace(/^0+/, "") || "0";
  } else if (intPart === "" && hasComma) {
    intPart = "0";
  }
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return hasComma ? `${grouped},${decPart}` : grouped;
}

export function parseTopupAmount(raw) {
  const cleaned = String(raw || "").trim().replace(/\./g, "").replace(",", ".");
  if (!cleaned) return NaN;
  return Number(cleaned);
}

export function handleTopupKeydown(ev) {
  const input = ev.currentTarget;
  const start = input.selectionStart;
  const end = input.selectionEnd;
  if (start === null || end === null || start !== end) return;
  if (ev.key === "Backspace" && start > 0 && input.value[start - 1] === ".") {
    input.setSelectionRange(start - 1, start - 1);
  } else if (ev.key === "Delete" && start < input.value.length && input.value[start] === ".") {
    input.setSelectionRange(start + 1, start + 1);
  }
}

export function handleTopupInput(ev) {
  const input = ev.currentTarget;
  const selStart = input.selectionStart !== null ? input.selectionStart : input.value.length;
  const sigCount = countSignificantBefore(input.value, selStart);
  const formatted = formatTopupDisplay(input.value);
  if (input.value !== formatted) {
    input.value = formatted;
    const nextPos = findCursorPos(formatted, sigCount);
    input.setSelectionRange(nextPos, nextPos);
  }
}

export async function handleTopupSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const amountVal = parseTopupAmount(document.getElementById("topup-amount").value);
  const box = document.getElementById("topup-result");
  if (!Number.isFinite(amountVal) || amountVal <= 0) {
    showBanner("err", "Top-up amount must be greater than 0.");
    return;
  }

  try {
    const res = await withBusy(btn, "Topping up...", () =>
      apiJson("/local/topup", {
        method: "POST",
        body: { amount: amountVal },
      })
    );
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(
      renderCipherPair({
        title: "Top-Up Amount (amount_ct)",
        ct_b64: res.amount_ct.ct_b64,
        snippet: res.amount_ct.snippet,
        rightLabel: "Client Input (Before Encryption)",
        displayLines: [
          { strong: true, text: formatNumber(res.amount) },
          { strong: false, text: `input: ${String(res.amount)}` },
        ],
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "New Balance After Top Up",
        ct_b64: res.balance.ct_b64,
        snippet: res.balance.snippet,
        rawValue: res.balance.raw_value,
        isNegative: res.balance.is_negative,
      })
    );
    showBanner("ok", `Top up for '${res.user_id}' completed.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

export async function handleTransactSubmit(ev) {
  ev.preventDefault();
  const btn = ev.submitter;
  const productId = document.getElementById("transact-product").value;
  const qtyVal = Number(document.getElementById("transact-quantity").value);
  const discountRaw = document.getElementById("transact-discount").value;
  const discountCode = discountRaw ? discountRaw : null;
  const box = document.getElementById("transact-result");

  if (!productId) {
    showBanner("err", "Select a product first (reload catalog if empty).");
    return;
  }
  if (!Number.isFinite(qtyVal) || qtyVal <= 0) {
    showBanner("err", "Quantity must be greater than 0.");
    return;
  }

  try {
    const res = await withBusy(btn, "Processing Order...", () =>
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
        text: `Transaction ID: ${res.transaction_id} | Product: ${res.product_id} (${res.product_name}) | Promo: ${res.discount_code || "No Promo"}`,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Quantity Sent (quantity_ct)",
        ct_b64: res.quantity_ct.ct_b64,
        snippet: res.quantity_ct.snippet,
        rightLabel: "Client Input (Before Encryption)",
        displayLines: [
          { strong: true, text: String(res.quantity) },
          { strong: false, text: `input: ${String(res.quantity)}` },
        ],
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Metadata Sent (metadata_ct)",
        ct_b64: res.metadata_ct.ct_b64,
        snippet: res.metadata_ct.snippet,
        rightLabel: "Client Input Vector",
        displayLines: [
          { strong: false, text: `Product: ${res.product_id} (${res.product_name})` },
          { strong: false, text: `Quantity: ${String(res.quantity)}` },
          { strong: false, text: `Promo: ${res.discount_code || "No Promo (0)"}` },
        ],
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Bill (bill_ct)",
        ct_b64: res.bill.ct_b64,
        snippet: res.bill.snippet,
        rawValue: res.bill.raw_value,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Updated Balance (balance_ct)",
        ct_b64: res.balance.ct_b64,
        snippet: res.balance.snippet,
        rawValue: res.balance.raw_value,
        isNegative: res.balance.is_negative,
      })
    );
    showBanner("ok", `Order ${res.transaction_id} completed.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}

export async function handleLoadTransactions(btn) {
  const box = document.getElementById("transactions-result");
  try {
    const res = await withBusy(btn, "Loading History...", () => apiJson("/local/transactions"));
    clearNode(box);
    box.classList.remove("hidden");

    if (!res.transactions || res.transactions.length === 0) {
      box.appendChild(el("p", { text: "No transaction history for this account yet." }));
      return;
    }

    box.appendChild(
      el("p", {
        className: "hint-text",
        text: `Showing ${res.count} transactions for '${res.user_id}' (oldest first).`,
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
          text: `Quantity: ${meta.quantity_rounded !== null ? meta.quantity_rounded : formatNumber(meta.quantity)} (raw: ${String(meta.quantity)})`,
        });
        metaLines.push({
          strong: false,
          text: `Promo: ${meta.discount_code || "No Promo"}`,
        });
      } else {
        metaLines.push({
          strong: false,
          text: `raw_slots: ${JSON.stringify(meta.raw_slots || [])}`,
        });
      }

      const metaPair = renderCipherPair({
        title: "Transaction Metadata (metadata_ct)",
        ct_b64: meta.ct_b64,
        snippet: meta.snippet,
        displayLines: metaLines,
        warnings: meta.recovery_ok ? [] : (meta.warnings || ["Metadata recovery failed"]),
      });

      const billPair = renderCipherPair({
        title: "Bill (bill_ct)",
        ct_b64: tx.bill.ct_b64,
        snippet: tx.bill.snippet,
        rawValue: tx.bill.ok ? tx.bill.raw_value : undefined,
        errorText: tx.bill.ok ? null : (tx.bill.error || "Failed to decrypt bill_ct"),
      });

      box.appendChild(
        el("div", { className: "tx-card" }, [
          el("div", { className: "tx-card-header" }, [
            el("span", { className: "mono", text: `ID: ${tx.transaction_id}` }),
            el("span", { text: `Time: ${tx.created_at || "-"}` }),
          ]),
          metaPair,
          billPair,
        ])
      );
    }
    showBanner("ok", `Loaded ${res.count} transactions.`);
  } catch (err) {
    clearNode(box);
    box.classList.remove("hidden");
    box.appendChild(el("div", { className: "negative-alert", text: err.message }));
    showBanner("err", err.message);
  }
}
