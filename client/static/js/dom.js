export function el(tag, attrs, children) {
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

export function clearNode(node) {
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

export function showBanner(kind, message) {
  const banner = document.getElementById("global-banner");
  const text = document.getElementById("global-banner-text");
  banner.className = `banner banner-${kind}`;
  text.textContent = message;
}

export function hideBanner() {
  const banner = document.getElementById("global-banner");
  banner.className = "banner hidden";
}

export function formatNumber(val) {
  if (typeof val !== "number" || !Number.isFinite(val)) {
    return "-";
  }
  return val.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export async function copyText(text, label) {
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
    showBanner("ok", `${label || "Text"} copied to clipboard.`);
  } catch (_err) {
    showBanner("err", "Failed to copy to clipboard.");
  }
}

export async function withBusy(control, loadingLabel, fn) {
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

export function arrayBufferToBase64(buffer) {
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
export function renderCipherPair(opts) {
  const ctB64 = opts.ct_b64 || "";
  const snippet = opts.snippet || ctB64;
  const charCount = ctB64.length;

  const leftCol = el("div", { className: "cipher-col" }, [
    el("span", { className: "cipher-col-label", text: opts.leftLabel || "Ciphertext Base64" }),
    el("code", { className: "cipher-snippet", text: snippet }),
    el("span", { className: "raw-value-line", text: `Length: ${charCount.toLocaleString("en-US")} chars` }),
    el("div", { className: "btn-group" }, [
      el("button", {
        type: "button",
        className: "sw-btn sw-btn-default sw-btn-sm",
        text: "Copy Full Base64",
        onClick: () => copyText(ctB64, opts.title || "Ciphertext Base64"),
      }),
    ]),
  ]);

  const rightChildren = [
    el("span", { className: "cipher-col-label", text: opts.rightLabel || "Decrypted" }),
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
        text: `Recovery warning: ${opts.warnings.join("; ")}`,
      })
    );
  }

  if (opts.isNegative === true) {
    rightChildren.push(
      el("div", {
        className: "negative-alert",
        text: "Insufficient balance (negative balance)",
      })
    );
  }

  const rightCol = el("div", { className: "cipher-col" }, rightChildren);
  return el("div", { className: "cipher-pair" }, [
    el("div", { className: "cipher-pair-title", text: opts.title || "Encrypted Value" }),
    leftCol,
    rightCol,
  ]);
}
