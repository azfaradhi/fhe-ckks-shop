import { apiJson } from "./api.js";
import { clearNode, el, formatNumber, renderCipherPair, showBanner, withBusy } from "./dom.js";
import { state } from "./state.js";

export async function loadCatalog() {
  const prodSelect = document.getElementById("transact-product");
  const discSelect = document.getElementById("transact-discount");
  try {
    state.catalog = await apiJson("/local/catalog");
    clearNode(prodSelect);
    for (const p of state.catalog.products || []) {
      prodSelect.appendChild(
        el("option", {
          value: p.product_id,
          text: `${p.name} (Rp ${formatNumber(Number(p.price))})`,
        })
      );
    }
    clearNode(discSelect);
    discSelect.appendChild(el("option", { value: "", text: "No Promo" }));
    for (const d of state.catalog.discounts || []) {
      const parts = [];
      if (d.percent) parts.push(`${Math.round(Number(d.percent) * 100)}% off`);
      if (d.fixed) parts.push(`${formatNumber(Number(d.fixed))} off`);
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
    prodSelect.appendChild(el("option", { value: "", text: "(Catalog unavailable - server unreachable)" }));
    clearNode(discSelect);
    discSelect.appendChild(el("option", { value: "", text: "No Promo" }));
    if (state.activeTab === "transact") {
      showBanner("err", err.message);
    }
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
        text: `Transaction ID: ${res.transaction_id} | Product: ${res.product_name} | Promo: ${res.discount_code || "No Promo"}`,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Quantity Sent",
        ct_b64: res.quantity_ct.ct_b64,
        snippet: res.quantity_ct.snippet,
        rightLabel: "Client Input",
        displayLines: [
          { strong: true, text: String(res.quantity) },
          { strong: false, text: `input: ${String(res.quantity)}` },
        ],
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Metadata Sent",
        ct_b64: res.metadata_ct.ct_b64,
        snippet: res.metadata_ct.snippet,
        rightLabel: "Client Input Vector",
        displayLines: [
          { strong: false, text: `Product: ${res.product_name}` },
          { strong: false, text: `Quantity: ${String(res.quantity)}` },
          { strong: false, text: `Promo: ${res.discount_code || "No Promo (0)"}` },
        ],
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Bill",
        ct_b64: res.bill.ct_b64,
        snippet: res.bill.snippet,
        rawValue: res.bill.raw_value,
      })
    );
    box.appendChild(
      renderCipherPair({
        title: "Updated Balance",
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
