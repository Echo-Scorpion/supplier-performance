"use strict";
const data = JSON.parse(document.getElementById("payload").textContent, (key, value) => {
    if (typeof value === "number" && Number.isInteger(value) && !Number.isSafeInteger(value)) {
        document.getElementById("main").textContent = "A value exceeds exact browser precision. Use the original evidence JSON.";
        throw new Error("Value out of range");
    }
    return value;
});
const main = document.getElementById("main");
const actions = document.getElementById("actions");
const missing = "Unknown";
function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
        if (v == null || v === false) continue;
        if (typeof v === "function") node.addEventListener(k, v);
        else if (k === "class") node.className = v;
        else node.setAttribute(k, v === true ? "" : String(v));
    }
    for (const c of children.flat(Infinity)) {
        if (c !== null && c !== undefined && c !== false) node.append(c instanceof Node ? c : String(c));
    }
    return node;
}
const div = (cls, ...kids) => el("div", {class:cls}, ...kids);
const p = (...kids) => el("p", {}, ...kids);
const hint = (...kids) => el("p", {class:"hint"}, ...kids);
const small = (...kids) => el("small", {}, ...kids);
const strong = (...kids) => el("strong", {}, ...kids);
const button = (name, click, attrs={}) => el("button", {type:"button", click, ...attrs}, name);
const badge = (label, tone="neutral") => el("span",{class:"tag "+tone},label);
const eyebrow = (label) => div("kicker",label);
const summary = (name, ...kids) => el("details",{},el("summary",{},name),...kids);
const pretty = obj => el("pre",{},JSON.stringify(obj,null,2));
const section = (label,...kids) => el("section",{},el("h3",{},label),...kids);
const card = (label, ...kids) => el("section",{class:"panel padded stack"},el("h2",{},label),...kids);
const fmt = value => value == null ? missing : typeof value === "number" ? value.toLocaleString("en-US") : String(value);
const dec = (n, digits=2) => n == null ? "—" : n.toFixed(digits);
const pct = n => n == null ? "—" : (100*n).toFixed(1)+"%";
const cash = cents => cents == null ? "Unpriced" : (cents/100).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const dayText = d => d ? new Intl.DateTimeFormat("en-GB",{day:"numeric", month:"short", year:"numeric",timeZone:"UTC"}).format(new Date(d.slice(0,10)+"T00:00:00Z")) : missing;
const stamp = d => d ? d.replace("T"," ").replace(/\+00:00$/, " UTC") : missing;
const announce = text => { document.getElementById("announce").textContent = text; };
const status = flag => flag == null ? badge("Unscored") : flag ? badge("Met","good") : badge("Missed","bad");
function title(kicker, heading, sub) {
    return div("title",eyebrow(kicker),el("h1",{},heading),div("sub",sub));
}
function metrics(pairs, compact=false) {
    return el("dl",{class:compact ? "metrics compact" : "metrics"},
        pairs.map(([name,value])=>div("",el("dt",{},name),el("dd",{},value instanceof Node ? value : fmt(value)))));
}
function table(headers, rows, label, highlights=[]) {
    if (!rows.length) return hint("No records for this view.");
    const head = el("thead",{},el("tr",{},headers.map(h=>el("th",{scope:"col"},h))));
    const body = el("tbody",{},rows.map((r,i)=>el("tr",{class:highlights.includes(i)?"highlight":""},
        r.map((c,j)=>el("td",{"data-field":headers[j]},div("value",c == null ? missing : c))))));
    return el("div",{class:"scroll",role:"region","aria-label":label,tabindex:0},
        el("table",{"aria-label":label},head,body));
}
function notice(heading, body, tone="") {
    return div("notice "+tone,strong(heading),p(body));
}
function save(filename, value) {
    const url = URL.createObjectURL(new Blob([JSON.stringify(value,null,2)+"\n"],{type:"application/json"}));
    const a = el("a",{href:url,download:filename});
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),10000);
    announce("Requested local download of "+filename);
}
function headActions() {
    actions.append(button("Save JSON",()=>save("supply-"+(data.snapshot||"review").slice(0,10)+".json",data)),
                   button("Print",()=>window.print()));
}
function footer() {
    return el("footer",{},p("Local review only. No messages, reservations or schedule changes are sent."),
              data.snapshot ? p("Snapshot ",el("code",{},data.snapshot)) : null);
}
