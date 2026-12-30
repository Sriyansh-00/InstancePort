const $ = (s) => document.querySelector(s),
  esc = (v) =>
    String(v)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll('"', "&quot;"),
  fmt = (n) => n.toLocaleString("en-US");
const pages = [
    "Dashboard",
    "New Migration",
    "Migration History",
    "Logs",
    "Settings",
  ],
  steps = ["Connections", "Tables", "Validation", "Configuration", "Review"];
const paths = [
  "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  "M3 7h18l-5-5M21 17H3l5 5",
  "M3 12a9 9 0 1 0 3-7L3 8 M3 3v5h5 M12 7v5l4 2",
  "M4 5h16M4 12h16M4 19h12",
  "M3 6h18M3 18h18M8 3v6M16 15v6",
];
$("nav").innerHTML = pages
  .map(
    (p, i) =>
      `<button onclick="go(${i})"><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="${paths[i]}"/></svg>${p}</button>`,
  )
  .join("");
const tag = (s) =>
  `<span class="tag ${["Completed", "Compatible", "Verified"].includes(s) ? "good" : ["Blocked", "References missing", "Stopped", "Error", "Failed"].includes(s) ? "bad" : ""}">${s}</span>`;
const button = (text, action, kind = "", off = false) =>
  `<button class="${kind}" onclick="${action}" ${off ? "disabled" : ""}>${text}</button>`;
const stats = (o) =>
  '<div class="stats">' +
  Object.entries(o)
    .map(([k, v]) => `<div><small>${k}</small><b>${fmt(v)}</b></div>`)
    .join("") +
  "</div>";
const table = (cols, rows) =>
  '<div class="scroll"><table><thead><tr>' +
  cols.map((c) => "<th>" + c + "</th>").join("") +
  "</tr></thead><tbody>" +
  rows
    .map((r) => "<tr>" + r.map((c) => "<td>" + c + "</td>").join("") + "</tr>")
    .join("") +
  "</tbody></table></div>";
const select = (opts, val, action) =>
  `<select onchange="${action}">${opts.map((x) => `<option ${x === val ? "selected" : ""}>${x}</option>`).join("")}</select>`;
const tick = (text, val, action) =>
  `<label><input type="checkbox" ${val ? "checked" : ""} onchange="${action}"> ${text}</label>`;
const route = () => hosts.map(esc).join(" → ");
function dashboard() {
  return (
    stats({
      "Total runs": runs.length,
      Completed: runs.filter((r) => r.state === "Completed").length,
      Failed: runs.filter((r) => r.state === "Failed").length,
      "In progress": active ? 1 : 0,
    }) +
    `<section class="hero"><div class="row"><div><small>${active ? "ACTIVE MIGRATION" : "MIGRATION WORKSPACE"}</small><h2>${active ? esc(active.label) : "Move records between instances"}</h2><p>${active ? active.progress + "% · " + active.state : "Compare fields and references before copying records."}</p></div>${button(active ? "View progress →" : "New migration →", "go(1)")}</div><div class="flow"><b>${esc(hosts[0])}</b>→<b>${esc(hosts[1])}</b></div></section>
 <section><div class="row"><h2>Recent migrations</h2>${button("View history →", "go(2)", "link")}</div>${jobList(runs.slice(0, 4))}</section><div class="grid">${hosts.map((h, i) => `<section><div class="row"><h3>${i ? "Target" : "Source"} instance</h3>${tag(tested[i] ? "Verified" : "Not tested")}</div><p>${esc(h)}</p></section>`).join("")}</div>`
  );
}
