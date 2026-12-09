export const state = {
  status: null,
  catalog: null,
  activeTab: "accounts",
};

export function getAccountsList() {
  return (state.status && state.status.accounts && state.status.accounts.accounts) || [];
}

export function getActiveAccountObj() {
  const activeId = state.status && state.status.accounts && state.status.accounts.active_user_id;
  if (!activeId) return null;
  return getAccountsList().find((a) => a.user_id === activeId) || null;
}

export function clearAccountScopedResults() {
  for (const id of ["export-result", "balance-result", "topup-result", "transact-result", "transactions-result"]) {
    const box = document.getElementById(id);
    if (!box) continue;
    while (box.firstChild) {
      box.removeChild(box.firstChild);
    }
    box.classList.add("hidden");
  }
}
