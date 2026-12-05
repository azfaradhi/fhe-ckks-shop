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
        rightLabel: "Client Input",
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
