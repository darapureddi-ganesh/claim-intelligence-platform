// One review screen. Document text is untrusted: it is only ever set with textContent, never innerHTML.
const $ = (id) => document.getElementById(id);
const ACTION_LABEL = { accept: "Accept", edit: "Edit", reject: "Reject" };
let claim = null, pageId = null, pollTimer = null;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);  // strings become text nodes
  return node;
}

async function api(path, options = {}) {
  const r = await fetch(path, options);
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(body?.error?.message || `request failed (${r.status})`);
  return body;
}

const adjuster = () => $("adjuster").value.trim();
const say = (msg) => { $("status").textContent = msg; };

// ---- loading a claim file
async function setupLoaders() {
  $("adjuster").value = localStorage.getItem("adjuster") || "";
  $("adjuster").addEventListener("input", () => { localStorage.setItem("adjuster", adjuster()); render(); });
  try {
    const folders = await api("/v1/claim-files/dev-folders");
    for (const f of folders) $("dev-folder").append(el("option", { value: f }, f));
    $("dev-form").hidden = folders.length === 0;
  } catch { /* dev-load is off */ }
  $("dev-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      open_(await api("/v1/claim-files/dev-load", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ folder: $("dev-folder").value, variant: $("dev-variant").value }) }));
    } catch (err) { say(err.message); }
  });
  $("upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = new FormData();
    for (const f of $("files").files) form.append("files", f);
    form.append("policy_id", $("policy-id").value);
    try { open_(await api("/v1/claim-files", { method: "POST", body: form })); } catch (err) { say(err.message); }
  });
  window.addEventListener("hashchange", () => load(location.hash.slice(1)));
  if (location.hash.length > 1) load(location.hash.slice(1));
}

function open_(created) { location.hash = created.id; }

async function load(id) {
  clearTimeout(pollTimer);
  try { claim = await api(`/v1/claim-files/${encodeURIComponent(id)}`); } catch (err) { say(err.message); return; }
  if (claim.status === "failed") { say(`Reading failed (${claim.error_code}). Nothing was decided.`); }
  else if (claim.status !== "ready") {
    say(`Reading the documents: ${claim.status}. One page takes about 30 to 60 seconds.`);
    pollTimer = setTimeout(() => load(id), 3000);
  } else say(`${claim.claim_ref || claim.id}: ready for review.`);
  render();
}

// ---- rendering
function render() {
  if (!claim) return;
  $("review").hidden = false;
  renderPages(); renderFindings(); renderFields(); renderOutcome();
  $("export-md").href = `/v1/claim-files/${claim.id}/report?format=md`;
  $("export-json").href = `/v1/claim-files/${claim.id}/report?format=json`;
}

function renderPages() {
  const pages = claim.documents.flatMap((d) => d.pages.map((p) => ({ ...p, doc: d.doc_type || d.filename })));
  if (!pages.some((p) => p.id === pageId)) pageId = pages[0]?.id ?? null;
  $("pages").replaceChildren(...pages.map((p) => el("button", {
    type: "button", "aria-current": String(p.id === pageId), onclick: () => { pageId = p.id; renderPages(); },
  }, `${(p.doc_class || p.doc).replaceAll("_", " ")} p${p.number}`)));
  if (pageId) $("page-img").src = `/v1/pages/${pageId}/image`;
}

function quote(label, text, status) {
  return el("div", {}, el("span", { class: "label" }, label),
    status ? el("span", { class: `badge ${status}` }, status === "verified_fuzzy" ? "fuzzy" : status.replaceAll("_", " ")) : null,
    el("blockquote", {}, text));
}

function renderFindings() {
  const list = claim.findings.map((f) => {
    const history = el("ul", { class: "history" }, ...f.decisions.map((d) =>
      el("li", {}, `${d.adjuster_name}: ${ACTION_LABEL[d.action]}${d.edited_text ? ` "${d.edited_text}"` : ""} (${d.decided_at})`)));
    const editBox = el("textarea", { rows: "2", maxlength: "2000", "aria-label": "Your edited wording", hidden: "" });
    const decide = async (action) => {
      if (action === "edit" && editBox.hidden) { editBox.hidden = false; editBox.focus(); return; }
      try {
        await api(`/v1/findings/${f.id}/decision`, { method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ adjuster_name: adjuster(), action, edited_text: action === "edit" ? editBox.value : null }) });
        load(claim.id);
      } catch (err) { say(err.message); }
    };
    const disabled = adjuster() ? {} : { disabled: "", title: "Enter your name first" };
    return el("li", {},
      el("p", { class: "text" }, f.text),
      quote("Clause", f.clause_quote, null),
      f.doc_quote ? quote("Document", f.doc_quote, f.doc_quote_status) : null,
      el("div", { class: "actions" },
        ...["accept", "edit", "reject"].map((a) => el("button", { type: "button", onclick: () => decide(a), ...disabled }, ACTION_LABEL[a])),
        editBox),
      f.decisions.length ? history : null);
  });
  if (claim.status !== "ready") {  // never let "no issues" show before the rules have run
    const msg = claim.status === "failed" ? "Reading failed, so the rules did not run. Check the original pages."
      : "The documents are still being read.";
    $("findings").replaceChildren(el("li", {}, msg));
    $("unverified").replaceChildren(el("li", {}, msg));
    return;
  }
  $("findings").replaceChildren(...(list.length ? list : [el("li", {}, "The rules found no possible issues.")]));
  $("unverified").replaceChildren(...(claim.could_not_verify.length
    ? claim.could_not_verify.map((f) => el("li", {}, f.text, f.doc_quote ? quote("Document quote not found", f.doc_quote, "could_not_verify") : null))
    : [el("li", {}, "None.")]));
}

function renderFields() {
  const pageLabel = Object.fromEntries(claim.documents.flatMap((d) =>
    d.pages.map((p) => [p.id, `${(p.doc_class || d.doc_type || d.filename).replaceAll("_", " ")} p${p.number}`])));
  const rows = claim.fields.map((f) => {
    const check = f.quote_status === "could_not_verify" || f.confidence === "low";
    return el("tr", { class: check ? "check" : "", "data-page": f.page_id, title: "Show this page",
      onclick: () => { pageId = f.page_id; renderPages(); } },
      el("td", {}, pageLabel[f.page_id] ?? ""), el("td", {}, f.name.replaceAll("_", " ")), el("td", {}, f.value ?? ""), el("td", {}, f.quote ?? ""),
      el("td", {}, check ? "check original page" : f.quote_status === "verified_fuzzy" ? "fuzzy match" : "found on page"));
  });
  $("fields").tBodies[0].replaceChildren(...rows);

  const rupees = (n) => n == null ? "" : Number(n).toLocaleString("en-IN", { minimumFractionDigits: 2 });  // "Rs." is in the header
  $("items").tBodies[0].replaceChildren(...claim.line_items.map((it) => {
    const check = it.quote_status === "could_not_verify";
    return el("tr", { class: check ? "check" : "", "data-page": it.page_id, title: "Show this page",
      onclick: () => { pageId = it.page_id; renderPages(); } },
      el("td", {}, pageLabel[it.page_id] ?? ""), el("td", {}, it.description), el("td", { class: "num" }, String(it.qty ?? "")),
      el("td", { class: "num" }, rupees(it.rate)), el("td", { class: "num" }, rupees(it.amount)),
      el("td", {}, check ? "check original page" : it.quote_status === "verified_fuzzy" ? "fuzzy match" : "found on page"));
  }));

  const u = claim.unverified || { fields: 0, line_items: 0 };
  $("unverified-warning").hidden = !(u.fields || u.line_items);
  $("unverified-warning").textContent = `${u.fields} field(s) and ${u.line_items} bill line(s) could not be verified `
    + "against the page, so the rules did not use them. A possible issue may be missing: check the original pages.";
}

function renderOutcome() {
  const o = claim.outcome;
  $("outcome").replaceChildren(...(o ? [el("div", { class: "recorded" },
    el("span", { class: "label" }, `Recorded by ${o.adjuster_name}, ${o.decided_at}`), el("blockquote", {}, o.outcome_note))] : []));
  $("outcome-form").hidden = Boolean(o);
  const open = claim.findings.filter((f) => f.decisions.length === 0).length;
  const blocked = claim.status !== "ready" ? "The documents are still being read."
    : open ? `Give a decision on every possible issue first (${open} left).`
    : !adjuster() ? "Enter your name first." : "";
  $("outcome-hint").textContent = blocked;
  $("outcome-btn").disabled = Boolean(blocked);
}

$("outcome-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api(`/v1/claim-files/${claim.id}/outcome`, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ adjuster_name: adjuster(), outcome_note: $("outcome-note").value }) });
    load(claim.id);
  } catch (err) { say(err.message); }
});

setupLoaders();
