export async function apiJson(path, options) {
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
    const err = new Error(data.error || `Request failed (${resp.status})`);
    err.status = resp.status;
    err.data = data;
    throw err;
  }
  return data;
}

export async function downloadBlob(path, fetchOptions, filename) {
  const resp = await fetch(path, fetchOptions);
  if (!resp.ok) {
    let errMsg = `Download failed (${resp.status})`;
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
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
