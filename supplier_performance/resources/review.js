const routes = {buyer:"Purchasing", inspection:"Inspection", monitor:"Monitor", done:"No action",
                excluded:"Cancelled", receiving:"Receiving", planning:"Planning"};
const reasons = {open:"Open", no_promise:"No eligible promise", cancelled:"Cancelled"};
const routeTone = {buyer:"bad", inspection:"warn", receiving:"warn", done:"good"};
const changed = new Map((data.changes?.lines || []).map(row=>[row.line,row.fields]));
const jobs = data.jobs || [];
const narrow = window.matchMedia("(max-width:850px)");
const pageSize = 40;
const byId = new Map(data.lines.map(line=>[line.line,line]));
const search = el("input",{type:"search",placeholder:"Release, receipt, part or supplier", "aria-label":"Find a release"});
const select = el("select",{"aria-label":"Filter releases"});
const filters = [
    ["All releases",()=>true],
    ["Needs follow-up",x=>!["done","excluded","monitor"].includes(x.route)],
    ["Moved commitment",x=>x.original_due !== x.frozen_due],
    ["Original missed",x=>x.met_original === false],
    ["Waiting for clearance",x=>x.stock ? x.stock.held>0 : x.waiting>0],
    ["Outstanding pieces",x=>x.state==="active" && x.outstanding>0],
    ["Excluded from score",x=>!!x.excluded],
    ["Changed since review",x=>changed.has(x.line)],
    ...Object.entries(routes).map(([code,name])=>["Owner · "+name,x=>x.route===code])
];
filters.forEach(([name,match],i)=>{
    const n = data.lines.filter(match).length;
    if (!i || n) select.append(el("option",{value:i},name+" ("+n+")"));
});
let selected = data.lines[0], filtered = data.lines, page = 0;
const count = small();
const queueList = div("queue-list");
const pager = div("between pager");
const queue = el("aside",{class:"panel queue","aria-label":"Releases"},
    div("queue-head",div("between",el("h2",{},"Releases"),count),search,select),queueList,pager);
const detail = el("article",{class:"panel detail stack",tabindex:"-1","aria-label":"Release detail"});
const columns = div("columns",queue,detail);
const back = () => {
    columns.classList.remove("showing");
    (queueList.querySelector('[aria-current="true"]') || search).focus();
};
function scorecard() {
    const counts = metrics([["Original met",data.met_original],["Frozen met",data.met_frozen],
                            ["Scored releases",data.scored_lines],["Excluded",data.lines.length-data.scored_lines]]);
    const excluded = Object.entries(data.exclusions).map(([k,n])=>reasons[k]+" "+n);
    const note = !data.scored_lines ? "No score. No eligible completed release." :
        "Both counts use the same completed releases. Inspection time never changes the physical score.";
    const score = div("panel score",counts,div("foot",small(note),
        excluded.length ? small("Excluded · "+excluded.join("  ·  ")) : null));
    if (data.due) {
        score.append(summary("Due quantities, including open releases",
            table(["Promise","Due releases","Missed","Pieces late","Still outstanding"],
                ["original","frozen"].map(k=>{const d=data.due[k];return [k==="original"?"Original":"Frozen",
                    d.releases,d.misses,d.pieces_late,d.still_outstanding]}),"Due releases"),
            hint("Separate from the score. Only commitments through the last closed plant day are due. A partial release counts once, with the undelivered pieces at its deadline.")));
    }
    return score;
}
function queueStatus(x) {
    if (x.excluded) return reasons[x.excluded]+" · "+x.received+" of "+x.qty+" arrived";
    return "Original "+(x.met_original?"met":"missed")+" · Frozen "+(x.met_frozen?"met":"missed");
}
function renderQueue() {
    count.textContent = fmt(filtered.length)+" of "+fmt(data.lines.length);
    const slice = filtered.slice(page*pageSize,(page+1)*pageSize);
    const buttons = slice.map(x=>{
        const b = button(div("",div("between",strong(x.line),badge(routes[x.route],routeTone[x.route])),
            div("",queueStatus(x)),small([x.plant,x.part,x.cleared+" of "+x.qty+" cleared",
              changed.has(x.line)?"Changed":null].filter(Boolean).join(" · "))),
            ()=>choose(x,true), {class:"release","aria-current":x===selected?"true":"false"});
        b.addEventListener("keydown",e=>{
            const i = filtered.indexOf(x);
            const dest = {ArrowUp:i-1,ArrowDown:i+1,End:filtered.length-1,Home:0}[e.key];
            if (Number.isInteger(dest)) {
                e.preventDefault();
                choose(filtered[Math.max(0,Math.min(filtered.length-1,dest))],false);
            }
        });
        return b;
    });
    queueList.replaceChildren(...buttons);
    if (!buttons.length) queueList.append(div("padded stack",p("No matching releases."),button("Clear filters",()=>{
        search.value="";select.value="0";filter();search.focus();
    })));
    pager.hidden=filtered.length<=pageSize;
    pager.replaceChildren(button("Previous",()=>choose(filtered[(page-1)*pageSize],false),{disabled:page===0}),
        small((page+1)+" / "+Math.ceil(filtered.length/pageSize)),
        button("Next",()=>choose(filtered[(page+1)*pageSize],false),{disabled:(page+1)*pageSize>=filtered.length}));
}
function choose(item,open) {
    selected = item;
    page = Math.max(0,Math.floor(filtered.indexOf(item)/pageSize));
    renderQueue();
    renderDetail();
    if (open && narrow.matches) {
        columns.classList.add("showing");
        detail.focus();
        detail.scrollIntoView({block:"start"});
    } else if (open) {
        detail.focus({preventScroll:true});
        if (detail.getBoundingClientRect().top < 0) detail.scrollIntoView({block:"start"});
    } else queueList.querySelector('[aria-current="true"]')?.focus();
    announce(item.line+" selected. "+routes[item.route]+". "+queueStatus(item));
}
function filter() {
    const needle=search.value.trim().toLowerCase();
    const match=filters[Number(select.value)][1];
    filtered=data.lines.filter(x=>match(x) && (!needle || [x.line,x.part,x.plant,x.supplier,...x.receipts.map(r=>r.receipt)]
        .some(v=>v && v.toLowerCase().includes(needle))));
    if (!filtered.includes(selected)) selected=filtered[0];
    page=Math.max(0,Math.floor(filtered.indexOf(selected)/pageSize));
    renderQueue(); renderDetail(); announce(count.textContent+" releases");
}
search.addEventListener("input",filter);
select.addEventListener("change",filter);
search.addEventListener("keydown",e=>{
    if (e.key==="Enter" && selected) {e.preventDefault();choose(selected,true);}
});
document.addEventListener("keydown",e=>{
    if (document.querySelector("dialog[open]")) return;
    if (e.key==="Escape" && (columns.classList.contains("showing") || detail.contains(document.activeElement))) back();
});
function bias(days) {
    if (days==null) return "Awaiting score";
    if (days===0) return "On the due date";
    return Math.abs(days)+(Math.abs(days)===1?" day ":" days ")+(days>0?"late":"early");
}
function commitment(x,key) {
    const flag=x["met_"+key], late=x[key+"_late_qty"];
    return div("callout",div("between",strong(key==="original"?"Original":"Frozen"),status(flag)),
        div("big",dayText(x[key+"_due"])),
        small(flag==null?reasons[x.excluded]:bias(x[key+"_bias_days"]),
              late!=null?" · "+late+" late pieces":""));
}
function visual(x) {
    const parts = x.stock ? [
        [x.state==="cancelled"?"Outside planning":"Free",x.stock.free,"#00776a"],["Reserved",x.stock.reserved,"#2b5b8e"],
        ["At station",x.stock.delivered,"#4e3878"],["On hold",x.stock.held,"#af7200"],
        ["At gate",x.stock.at_gate,"#9b5630"],["Rejected",x.stock.rejected,"#983423"],["Returned",x.stock.returned,"#813962"]
    ] : [["Cleared",x.cleared,"#00776a"],["Awaiting clearance",x.waiting,"#af7200"]];
    parts.push([x.state==="cancelled"?"Unreceived · cancelled":"Outstanding",x.outstanding,"#768b8e"]);
    const shown=parts.filter(a=>a[1]);
    return div("",div("bar",shown.map(([,n,c])=>el("span",{"aria-hidden":"true",style:"width:"+(100*n/x.qty)+"%;background:"+c}))),
        div("legend",shown.map(([k,n,c])=>el("span",{},el("i",{style:"background:"+c}),k+" "+fmt(n)))));
}
function evidencePanel(x) {
    const confirmed = table(["Confirmed","Due","Used for","Source"],
        x.promises.map(p=>[p.confirmed,p.due,p.use,p.source]),"Accepted commitments");
    const arrivals = table(["Receipt","Arrived","Pieces","Cleared","Source"],
        x.receipts.map(r=>[r.receipt,r.arrived,r.qty,r.clearances.length?
             r.clearances.map(c=>c.qty+" on "+c.day+" · "+c.source).join("\n"):missing,r.source]),"Arrival evidence");
    const sectionNode=section("Source evidence",p("Order ",strong(x.line)," · ",x.ordered," · ",x.source),
        hint("The first arrival freezes the score. Confirmations on that day or later remain visible."),
        confirmed, el("h3",{style:"margin-top:18px"},"Receipts and clearance"),arrivals);
    if(x.events) sectionNode.append(summary("Event history · "+x.events.length,
        table(["Event","Effective time","Recorded time","Fact","Evidence"],
            x.events.map(e=>[e.id,stamp(e.at),stamp(e.recorded_at),[e.kind,e.receipt,e.qty,e.job,e.due].filter(v=>v!=null).join(" · "),
                [e.supersedes?"Corrects "+e.supersedes:null,e.reason,e.replaced_by?"Replaced by "+e.replaced_by:null,
                 e.outside_cutoff?"Outside the review period · evidence only":null].filter(Boolean).join(" · ")||"Current"]),
            "Event history"),summary("Full event data",pretty(x.events))));
    return sectionNode;
}
function threshold(f) {
    const details = [
        ["Threshold arrived",dayText(f.arrival)],["Threshold cleared",dayText(f.cleared_on)],
        ["Awaiting arrival",f.awaiting_arrival],["Awaiting clearance",f.pending_clearance],
        ["Free on release",f.free],["Short from free",f.short_free]];
    const view=div("callout stack",div("between",strong(f.required_qty+" pieces by "+dayText(f.need_by)),
        badge(({forecast:"Shadow estimate",insufficient:"No estimate",observed:"Observed",changed:"Process changed"})[f.status],
            f.status==="observed"?"good":"warn")),metrics(details,true));
    if (f.earliest_receiving) view.append(small("Earliest receiving opportunity · "+stamp(f.earliest_receiving)));
    if (f.projected_receiving) view.append(small("First opening from the projected arrival on "+
        dayText(f.arrival_p50)+" · "+stamp(f.projected_receiving)));
    if (f.status==="forecast") {
        view.append(metrics([["Arrival median",dayText(f.arrival_p50)],["Clearance median",dayText(f.p50)],
             ["Clearance P90",dayText(f.p90)],["By need date",pct(f.probability_by_need)]],true),
             p(f.cohort+" · "+f.completed+" outcomes · "+f.censored+" still open."),
             small("Probabilities apply to the end of the plant day. A shift deadline needs separate timestamped evidence."),
             small("Estimated "+f.basis+" through "+f.history_through+". Rounded service date "+dayText(f.planning_date)+
                " ("+pct(f.planning_probability)+"). Only documented stock can cover a job."));
    } else view.append(small(f.reason));
    view.append(summary("Threshold calculation",pretty(f)));
    return view;
}
function stockPanel(x) {
    const out=section("Availability",visual(x));
    if (x.stock) {
        out.append(hint("Physical totals are cumulative. This balance separates remaining stock, reservations and station deliveries."));
        if (x.agreement) {
            const a=x.agreement;
            out.append(div("actions",strong("Agreement "+a.revision),badge(a.matches_minimum?"Order matches minimum":"Check order",a.matches_minimum?"good":"warn")),
                p("Demand "+a.demand+" · "+a.pack+" per pack · order multiple "+a.multiple+" packs · minimum "+a.packs+" packs ("+a.minimum+" pieces) · actual excess "+a.excess),
                hint(a.whole_packs+" whole packs add "+a.whole_pack_excess+" pieces. The order multiple adds "+a.multiple_excess+" more to the minimum."));
        }
        if(x.expedited) out.append(hint("Expedited · total recorded cost "+cash(x.expedite_cost_cents)+"."));
        if (x.lots.length) out.append(summary("Receiving windows and allocations",
            p("Calendar "+x.calendar_revision+" · local cutoff "+stamp(x.local_cutoff)),
            table(["Receipt","At gate","First eligible","Booked","On hold","Free","Reserved for","At station"],
                x.lots.map(l=>[l.receipt,stamp(l.arrived_at),stamp(l.eligible_at)+(l.eligible_revision?" · "+l.eligible_revision:""),l.booked,l.held,l.free,
                    Object.entries(l.reservations).map(a=>a.join(" · ")).join("\n")||"—",
                    Object.entries(l.station_deliveries).map(a=>a.join(" · ")).join("\n")||"—"]),"Receiving and allocations"),
            hint("A receiving window establishes eligibility only. Separate events document booking, inspection and delivery.")));
    } else out.append(hint("Free stock and station delivery are unknown. These files carry no allocation records."));
    if (x.forecasts?.length) out.append(div("stack actions",x.forecasts.map(threshold)));
    return out;
}

function showDispute(x) {
    const dialog = el("dialog",{"aria-labelledby":"dispute-title"});
    const category=el("select",{},["Promise history","Arrival or quantity","Clearance","Assignment","Other evidence"].map(k=>el("option",{},k)));
    const note=el("textarea",{rows:4,maxlength:1200,placeholder:"Which record should be checked, and why?"});
    const reviewed=el("input",{type:"checkbox"});
    const download=button("Save dispute",()=>{
        const item = {
            schema:"dispute-v1",snapshot:data.snapshot,policy:data.policy,as_of:data.as_of,known_at:data.known_at,
            line:x.line,category:category.value,reason:note.value.trim(),evidence:x,
            comparison:data.changes ? {previous:data.changes.previous,fields:changed.get(x.line)} : null,
            counts:{met_original:data.met_original,met_frozen:data.met_frozen,scored_lines:data.scored_lines}
        };
        save("dispute-"+(data.snapshot||"release").slice(0,10)+".json",item);
        dialog.close();
    },{class:"primary",disabled:true});
    const update=()=>{download.disabled=!(reviewed.checked && note.value.trim());};
    reviewed.addEventListener("change",update);
    note.addEventListener("input",update);
    dialog.append(div("stack",el("h2",{id:"dispute-title"},"Review a dispute · "+x.line),
        p("1. Check the source and both commitments. "+queueStatus(x)+"."),
        summary("Review the source rows",evidencePanel(x)),
        el("label",{},"2. Choose the evidence to review",category),
        el("label",{},"3. Record a reason",note),
        el("label",{class:"option"},reviewed,"I checked physical delivery separately from inspection."),
        small("Only a local JSON file is created. This draft includes the evidence shown here. No decision is changed."),
        div("between",button("Cancel",()=>dialog.close()),download)));
    dialog.addEventListener("close",()=>dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
}
function renderDetail() {
    if (!selected) {
        detail.replaceChildren(el("h2",{},"No release selected"),p("Clear the filters or check the observation cutoff."));
        return;
    }
    const x=selected;
    const evidence=evidencePanel(x);
    const stock=stockPanel(x);
    const go=node=>{
        node.tabIndex=-1;
        node.focus({preventScroll:true});
        node.scrollIntoView({block:"start"});
    };
    const lead=x.latest_due && x.latest_due!==x.frozen_due?hint("Latest update · "+dayText(x.latest_due)+" · Outside the frozen score."):null;
    const basis=[x.supplier,x.plant,x.part].filter(Boolean).join(" · ");
    const top=div("",button("← Releases",back,{class:"mobile"}),
        div("between",div("",eyebrow(basis||"Purchase release"),el("h2",{},x.line)),
           button("Review dispute",()=>showDispute(x))),
        div("actions",button("View evidence",()=>go(evidence)),button("Review availability",()=>go(stock))));
    const disposition=x.state==="cancelled" && x.received ?
        " Reconcile the disposition of received pieces. The cancelled release supplies no new job allocations." : "";
    detail.replaceChildren(top,notice(routes[x.route],x.reason+disposition,routeTone[x.route]||""),
        metrics([["Ordered",x.qty],["Arrived",x.received],["Cleared",x.cleared],
                 x.state==="cancelled"?["Active demand",0]:["Outstanding",x.outstanding]]),
        div("",div("split",commitment(x,"original"),commitment(x,"frozen")),lead));
    if (changed.has(x.line)) detail.append(summary("Compare revisions · "+Object.keys(changed.get(x.line)).length+" changed fields",
        small("Previous snapshot "+data.changes.previous),
        table(["Field","Previous","Current"],Object.entries(changed.get(x.line)).map(([key,pair])=>
            [key,typeof pair.before==="object" && pair.before ? pretty(pair.before):fmt(pair.before),
                 typeof pair.after==="object" && pair.after ? pretty(pair.after):fmt(pair.after)]),"Changes to release")));
    const days = (d,v)=>d ? dayText(d)+" · "+v+(v===1?" day":" days"):missing;
    detail.append(stock,section("Elapsed from order",metrics([["First clearance",days(x.first_usable,x.first_usable_days)],
        ["All arrived",days(x.complete_receipt,x.complete_receipt_days)],
        ["All cleared",days(x.complete_usable,x.complete_usable_days)]],true)),evidence);
}
function jobTable(list) {
    return table(["Job","Plant · Part","Need by","Need","Reserved","At station","Assigned once","Short","Station status"],
        list.map(j=>[j.job,j.plant+" · "+j.part,stamp(j.need_by),j.qty,j.reserved,j.delivered,
            j.assignments.map(a=>a.line+" × "+a.qty+(a.late?" (late)":"")).join("\n")||"—",
            j.short?badge(j.short+" short","bad"):0,div("",j.material_ready?badge("Delivered","good"):badge("Unconfirmed","warn"),
                j.station_by_need===false?small(" Original deadline missed"):null,
                j.station_completed_at?small(" "+stamp(j.station_completed_at)):null)]),"Job coverage");
}
function planningPanel() {
    const total=jobs.reduce((sum,j)=>sum+j.short,0);
    const planner=card("Production coverage",
        div("between",p("Current supply · "+jobs.length+(jobs.length===1?" job":" jobs")),badge(total?total+(total===1?" piece short":" pieces short"):"Quantities covered",total?"bad":"good")),
        jobTable(jobs),
        hint("Named reservations are protected first. The earliest need takes the remaining free stock once. A job needs an actual delivery record to confirm material at the station."));
    planner.id="coverage";
    planner.tabIndex=-1;
    return planner;
}
function optionsPanel(o) {
    const labels=["Action","Short on original dates","Short on revised dates","New exposure","Success assumption","Cost","Expected net"];
    const preferred=o.options.findIndex(c=>c.name===o.review_first);
    const rows=[["Wait · Baseline",o.baseline.short,o.baseline.short,"—","—","0.00","0.00"],...o.options.map(c=>
        [c.name,c.short_original,c.short,c.new_shortages.join(", ")||"—",pct(c.success_bp/10000),cash(c.cost_cents),cash(c.net_cents)])];
    return card("Compare actions",
        notice(o.review_first?"Review first · "+o.review_first:"No action clears both checks",
          "A candidate must have positive expected net value and leave every other job at least as well covered on its original date."),
        table(labels,rows,"Alternatives",preferred>=0?[preferred+1]:[]),
        hint("Amounts in assumed currency units. Each prevented shortage piece is valued at "+cash(o.assumptions.short_piece_cost_cents)+
            ". Net = avoided short pieces × value × assumed success probability less action cost. These estimates do not authorize a change."),
        summary("Baseline supplies and assumptions",jobTable(o.baseline.jobs),pretty({supplies:o.assumptions.supplies,
            quality_slots:o.assumptions.quality_slots,slot_use:o.baseline.slot_use})),
        o.options.map(c=>summary(c.name,jobTable(c.jobs),pretty({actions:c.actions,slot_use:c.slot_use}))));
}
headActions();
const heading=title("Purchasing & quality","Supplier review",data.as_of?
    "As of "+stamp(data.as_of)+" · "+data.basis:"All supplied dates · "+data.basis);
if(jobs.length) {
    const planner=planningPanel();
    const shortage=jobs.reduce((n,j)=>n+j.short,0);
    heading.append(button("Production coverage · "+shortage+" short",()=>{planner.focus();planner.scrollIntoView();},{class:"primary"}));
    heading.classList.add("between");
    const meta=div("",...Array.from(heading.children).slice(0,-1));
    heading.prepend(meta);
    main.append(heading,scorecard(),div("stack",columns,planner,data.options?optionsPanel(data.options):null));
} else main.append(heading,scorecard(),columns);
if (data.known_at && data.known_at!==data.as_of) heading.after(notice("Knowledge cutoff · "+stamp(data.known_at),
    "This reconstruction may differ from the original decision. Check event recording times.","warn"));
if(data.changes) columns.before(div("panel padded",summary("Compare snapshots · "+data.changes.lines.length+
    " changed releases · "+data.changes.jobs.length+" changed jobs",small("Previous "+data.changes.previous),
    p("Removed releases · "+(data.changes.lines.filter(l=>!byId.has(l.line)).map(l=>l.line).join(", ")||"None")),
    pretty(data.changes))));
if(data.groups?.length) main.append(card("Comparable releases",
    hint("Each row is one supplier, plant, part, unit, quantity and inspection group. Small histories are descriptive only."),
    table(["Supplier","Plant","Part","Qty · Unit","Process","Original met","Frozen met","Scored","Excluded","Receipt days · median","Clearance days · median (range)"],
        data.groups.map(g=>[g.supplier,g.plant,g.part,g.qty+" "+g.unit,(g.inspection||"Unspecified")+(g.expedited?" · expedited":""),g.met_original,g.met_frozen,
             g.scored_lines,g.open+" open · "+g.no_promise+" no promise · "+g.cancelled+" cancelled",
             g.receipt_n?g.median_receipt_days+" (n="+g.receipt_n+")":missing,
             g.usable_n ? g.median_days+" ("+g.min_days+"–"+g.max_days+", n="+g.usable_n+")":missing]),"Like releases")));
main.append(footer());
renderQueue();
renderDetail();
