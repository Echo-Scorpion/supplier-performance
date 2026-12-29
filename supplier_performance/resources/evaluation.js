const overall = data.combined;
const labels = {challenger:data.strategy||"Shadow median",original:"Original due",latest:"Last confirmed",
    pooled:"Pooled delay",plant:"Plant delay",recent:"Last 20",quarter:"Quarter delay",
    revision:"Revision delay",lead:"Order to clearance",season_revision:"Quarter + revision",stage:"Stage median",
    cohort:"Same cohort median"};
const checks = {full_samples:"200 or more full releases",two_plants:"Two plants with 50 or more matches",
    mae:"At least 20% lower error",false_ready:"No extra false ready calls",
    supported_p90:"At least 200 P90 dates and 85–95% coverage",
    plant_p90:"85–95% P90 coverage at every supported plant, at least two plants"};
const fictional = data.source==="fictional";
const checkCard = card("Validation checks",
    notice(data.target_pass?"All numeric checks passed":"Keep in shadow mode",
        fictional?"Fictional inputs test the method. They cannot establish operational performance.":
        "Results describe the supplied evidence only. No changes are made to purchasing or scheduling.",data.target_pass?"good":"warn"),
    table(["Condition","Result"],Object.entries(data.full_line_checks).map(([name,yes])=>
        [checks[name],yes?badge("Passed","good"):badge("Review","warn")]),"Full-line checks"));
function modelTable(m) {
    const names=Object.keys(m.models).sort((a,b)=>m.models[a].mae-m.models[b].mae);
    if (!names.length) return p("No matched forecasts with a known outcome.");
    return table(["Method","MAE · days","Bias · days","Late pieces (n)","False ready","False alarms","Cost"],
        names.map(name=>{
            const s=m.models[name];
            return [labels[name]+(name===m.best_control?" · best control":""),dec(s.mae),dec(s.bias),
                s.quantity_n?fmt(s.late_pieces)+" ("+s.quantity_n+")":"—",s.false_ready,s.false_alarm,cash(s.cost_cents)];
        }),"Prediction errors",[names.indexOf("challenger")]);
}
function segmentTable(segments) {
    return table(["Group","Matched / total","Best control","Median model MAE","Improvement","P90 hits / dates","Coverage","Extra false ready"],
        Object.entries(segments).map(([k,m])=>{
            const control=m.models[m.best_control],candidate=m.models.challenger;
            return [k,m.matched+" / "+m.holdout,labels[m.best_control]||"—",dec(candidate?.mae),pct(m.improvement),
               m.p90_covered+" / "+m.p90_n,pct(m.coverage),candidate?candidate.false_ready-control.false_ready:"—"];
        }),"Matched history breakdown");
}
function chart(m) {
    if(!m.matched) return p("Insufficient evidence for a comparison.");
    const a=m.models[m.best_control], b=m.models.challenger;
    const max=Math.max(a.mae,b.mae,0.001);
    return div("stack",[[m.best_control,a,"#526b7a"],["challenger",b,"#00776a"]].map(([name,s,c])=>
        div("",div("between",strong(labels[name]),small(dec(s.mae)+" days")),
            div("bar",el("span",{style:"background:"+c+";width:"+(100*s.mae/max)+"%"})))));
}
const comparison=card("Full clearance error",chart(overall),
    metrics([["MAE reduction",pct(overall.improvement)],["P90 coverage",pct(overall.coverage)]]),
    p("MAE is the average absolute difference in calendar days. Positive bias means material cleared later than predicted."),
    hint("Strongest control by matched MAE, then fewer false ready calls. Predictions use earlier releases only."));
const resultCard=card("Methods on the same releases",modelTable(overall),
    p("Actual shortfall on the need date · "+fmt(overall.actual_short_by_need)+" pieces across "+overall.known_shortage_n+" releases with quantities. Moving a forecast leaves this unchanged."),
    hint("False ready means the prediction met the need date but the material did not. A false alarm reverses those outcomes. Late pieces are measured at each method’s predicted date."),
    small("Assumed cost per false ready call "+cash(data.false_ready_cents)+" · per false alarm "+cash(data.false_alarm_cents)+". Cost totals use these assumptions only."));
const segments=card("Where the estimates hold up",segmentTable(data.plants),
    summary("By earlier completed outcomes",segmentTable(data.depth)),
    summary("By decision quarter",segmentTable(data.quarters)),
    summary("By expedite status",segmentTable(data.expedite)),
    summary("Partial thresholds · outside the full-line target",p(data.partial.matched+" of "+data.partial.holdout+" matched."),modelTable(data.partial)));
const calibration=card("Uncertainty and calibration",
    metrics([["P90 hits",overall.p90_covered],["P90 dates",overall.p90_n],["P90 coverage",pct(overall.coverage)],
             ["Nearest day",pct(overall.planning_coverage)]]),
    p("P90 is the first day whose estimated clearance probability reaches 90%. The nearest-day alternative may be one day earlier. Only the raw P90 counts for validation."),
    table(["Probability by need","Cases","On time","Mean estimate","Observed"],
        overall.probability_bands.map(b=>[Math.round(100*b.from)+"–"+Math.round(100*b.to)+"%",b.n,b.on_time,pct(b.mean_forecast),pct(b.on_time/b.n)]),
        "Predicted and observed frequencies"),
    hint("Brier score "+dec(overall.brier,3)+" over "+overall.probability_n+" probabilities. Lower means less squared error."),
    hint("Separate arrival median · "+overall.arrival_n+" predicted arrivals · MAE "+dec(overall.arrival_mae)+" days · bias "+dec(overall.arrival_bias)+" days."));
const recordView=div("stack");
const field=el("input",{type:"search","aria-label":"Find a predicted release",placeholder:"Filter by release or plant"});
const mode=el("select",{"aria-label":"Outcome filter"},["All decisions","False ready","False alarms","Abstained","Unresolved"].map(s=>el("option",{},s)));
let limit=30;
function renderRows() {
    const rows=data.records.filter(r=>{
        const key=field.value.trim().toLowerCase(), score=r.scores?.challenger;
        return (r.line+" "+r.plant).toLowerCase().includes(key) &&
            [true,score?.false_ready,score?.false_alarm,["insufficient","changed"].includes(r.forecast.status),!r.actual][mode.selectedIndex];
    });
    const list=rows.slice(0,limit).map(r=>{
        const f=r.forecast, s=r.scores?.challenger;
        return [summary(r.line,pretty(r)),r.plant,r.need_by,f.status,f.p50,f.p90,r.actual,
               s?(s.false_ready?badge("False ready","bad"):s.false_alarm?badge("False alarm","warn"):"Agrees"):"Unmatched"];
    });
    recordView.replaceChildren(small("Showing "+list.length+" of "+rows.length+" decisions"),
        table(["Release","Plant","Need","Status","Median","P90","Actual","By need"],list,"Prediction detail"));
    if(limit<rows.length) recordView.append(button("Show more",()=>{limit+=30;renderRows();}));
}
[field,mode].forEach(input=>input.addEventListener("input",()=>{limit=30;renderRows();}));
renderRows();
headActions();
main.append(title(fictional?"Fictional history · shadow mode":"Shadow mode · "+data.source,
    "Forecast comparison",dayText(data.holdout_start)+" – "+dayText(data.through)+" · Rolling observations"),
    div("panel score",metrics([["Later releases",data.holdout],["Full matches",overall.matched],["Abstained",data.abstained],["Unresolved",data.unresolved]]),
        div("foot",small("Unresolved and abstained cases may overlap. Only paired forecasts with known outcomes enter the error comparison."))),
    div("stack",div("split",comparison,checkCard),resultCard,segments,calibration,
        card("Inspect a decision",div("split",field,mode),recordView)),footer());
