import {
  handleDownloadKey,
  handleExportText,
  handleImportSubmit,
  handleKeygenSubmit,
  handleUseAccount,
  loadCatalog,
  refreshStatus,
  syncImportModeVisibility,
  updateActivateKeyNote,
} from "./accounts.js";
import { hideBanner, withBusy } from "./dom.js";
import { handleDownloadRawLog, handleInspectDecryptSubmit, loadRawLog } from "./inspect.js";
import {
  handleActivateSubmit,
  handleCheckBalance,
  handleLoadTransactions,
  handleTopupInput,
  handleTopupKeydown,
  handleTopupSubmit,
  handleTransactSubmit,
} from "./services.js";
import { state } from "./state.js";

export function switchTab(tabName) {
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

export function bindEvents() {
  for (const btn of document.querySelectorAll(".tab-btn")) {
    btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
  }

  document.getElementById("btn-close-banner").addEventListener("click", hideBanner);
  document.getElementById("btn-refresh-status").addEventListener("click", (e) =>
    withBusy(e.currentTarget, "Refreshing...", async () => {
      await refreshStatus();
      await loadCatalog();
    })
  );
  document.getElementById("btn-refresh-accounts").addEventListener("click", (e) =>
    withBusy(e.currentTarget, "Loading...", refreshStatus)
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
  const topupInput = document.getElementById("topup-amount");
  topupInput.addEventListener("keydown", handleTopupKeydown);
  topupInput.addEventListener("input", handleTopupInput);
  document.getElementById("form-topup").addEventListener("submit", handleTopupSubmit);

  document.getElementById("btn-reload-catalog").addEventListener("click", (e) =>
    withBusy(e.currentTarget, "Loading...", loadCatalog)
  );
  document.getElementById("form-transact").addEventListener("submit", handleTransactSubmit);

  document.getElementById("btn-load-transactions").addEventListener("click", (e) =>
    handleLoadTransactions(e.currentTarget)
  );

  document.getElementById("form-inspect-decrypt").addEventListener("submit", handleInspectDecryptSubmit);
  document.getElementById("raw-log-filter").addEventListener("change", loadRawLog);
  document.getElementById("btn-refresh-raw-log").addEventListener("click", (e) =>
    withBusy(e.currentTarget, "Loading...", loadRawLog)
  );
  document.getElementById("btn-download-raw-log").addEventListener("click", (e) =>
    handleDownloadRawLog(e.currentTarget)
  );
}

export async function init() {
  bindEvents();
  syncImportModeVisibility();
  await refreshStatus();
  await loadCatalog();
}

document.addEventListener("DOMContentLoaded", init);
