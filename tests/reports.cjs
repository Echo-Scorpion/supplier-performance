// UI regression harness. All navigation stays on generated local files.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

async function check(browser) {
    const root = path.resolve(process.argv[2] || "work/demo");
    const output = path.resolve("work","browser");
    await fs.mkdir(output,{recursive:true});
    const context = await browser.newContext({viewport:{width:1340,height:950},reducedMotion:"reduce",offline:true});
    const page = await context.newPage();
    page.setDefaultTimeout(30000);
    const errors=[];
    const calls=[];
    page.on("pageerror",err=>errors.push(err.message));
    page.on("request",req=>{if(!req.url().startsWith("file:"))calls.push(req.url())});
    page.on("console",msg=>{if(msg.type()==="error")errors.push(msg.text())});
    const button = name=>page.getByRole("button",{name});
    const open = async name=>{
        await page.goto(pathToFileURL(path.join(root,name+".html")).href);
        assert.deepEqual(errors,[]);
        await page.locator("h1").waitFor();
    };
    const screenshot = async name=>page.screenshot({path:path.join(output,name+".png"),fullPage:true});
    const fits = async ()=>assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true);
    const download = async name=>{
        const [file]=await Promise.all([page.waitForEvent("download"),button(name).click()]);
        return JSON.parse(await fs.readFile(await file.path(),"utf-8"));
    };
    await open("index");
    await screenshot("index");
    assert.equal(await page.getByRole("link").count(),9);
    await page.getByRole("link",{name:/25-piece/}).click();
    await page.locator("#coverage").waitFor();
    await fits();
    await screenshot("planner");
    assert.match(await page.locator("#coverage").innerText(),/1 short/);
    assert.equal(await page.locator("#coverage").getByText("Unconfirmed").count(),2);
    await page.getByText("Receiving windows and allocations").click();
    assert.match(await page.locator("article").innerText(),/2027-01-19 08:00/);
    await button("Review dispute").click();
    assert.equal(await button("Save dispute").isEnabled(),false);
    await page.keyboard.press("Escape");
    assert.equal(await button("Review dispute").evaluate(b=>b===document.activeElement),true);
    await button("Review dispute").click();
    await page.getByRole("textbox").fill("Please check the fictional first arrival.");
    await page.getByRole("checkbox").check();
    const dispute=await download("Save dispute");
    assert.equal(dispute.schema,"dispute-v1");
    assert.equal(dispute.line,"PO-10");
    assert.equal(dispute.counts.met_original,0);
    assert.equal(dispute.evidence.source,"orders/PO-10");
    const saved=await download("Save JSON");
    assert.equal(saved.snapshot,dispute.snapshot);
    await page.reload();
    assert.equal(await page.getByRole("dialog").count(),0);
    await open("held");
    await screenshot("held");
    const search=page.getByRole("searchbox");
    await search.fill("ZZZ");
    await button("Clear filters").click();
    await search.press("Tab");
    await page.keyboard.press("Tab");
    await page.keyboard.press("ArrowDown");
    assert.equal(await page.locator('article h2').innerText(),"P3");
    await page.keyboard.press("ArrowUp");
    assert.equal(await page.locator('article h2').innerText(),"P2");
    await page.setViewportSize({width:360,height:800});
    await search.fill("R3");
    await search.press("Enter");
    assert.equal(await page.locator("article h2").innerText(),"P3");
    assert.equal(await page.locator("article").isVisible(),true);
    await fits();
    await screenshot("mobile");
    await page.keyboard.press("Escape");
    assert.equal(await button(/P3/).evaluate(b=>b===document.activeElement),true);
    assert.equal(await search.inputValue(),"R3");
    assert.equal(await page.locator("article").isVisible(),false);
    await fits();
    await page.setViewportSize({width:1220,height:900});
    await open("moved");
    assert.match(await page.locator("article").innerText(),/Outside the frozen score/);
    await button("Review availability").click();
    assert.match(await page.locator("article").innerText(),/8 pieces by 9 Jan 2027/);
    await open("correction");
    await page.getByText(/Compare revisions/).click();
    assert.match(await page.locator("article").innerText(),/met_frozen/);
    await page.getByText(/Event history ·/).click();
    assert.match(await page.locator("article").innerText(),/Corrects E06/);
    await open("returns");
    assert.match(await page.locator("article").innerText(),/Returned 12/);
    await open("competing");
    assert.match(await page.locator("main").innerText(),/Review first · Advance both balances/);
    // A user can choose the baseline's label as an option name. The priority
    // must follow the actual option, including when the baseline is worse.
    const highlighted=await page.evaluate(()=>{
        const comparison=structuredClone(data.options);
        comparison.options[1].name=comparison.review_first="Wait";
        const panel=optionsPanel(comparison);
        return Array.from(panel.querySelectorAll("tr.highlight"),row=>
            Array.from(row.cells,cell=>cell.textContent).slice(0,3));
    });
    assert.deepEqual(highlighted,[["Wait","0","0"]]);
    await open("quantity");
    await button(/Threshold/).click();
    assert.match(await page.locator("main").innerText(),/Review first · Check inspection capacity/);
    assert.match(await page.locator("article").innerText(),/83.3%/);
    await screenshot("quantity");
    await open("shift");
    await page.getByLabel("Outcome filter").selectOption({label:"Abstained"});
    assert.match(await page.locator("main").innerText(),/of 50 decisions/);
    await open("forecast");
    await fits();
    await screenshot("forecast");
    await page.getByLabel("Outcome filter").selectOption({label:"False ready"});
    await page.getByRole("searchbox").fill("East");
    assert.match(await page.locator("main").innerText(),/Showing 7 of 7 decisions/);
    await page.setViewportSize({width:350,height:780});
    await fits();
    assert.deepEqual(errors,[]);
    assert.deepEqual(calls,[]);
    await context.close();
}
(async()=>{
    const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE||undefined});
    try {
        console.log("Chromium",browser.version());
        await check(browser);
        console.log("Offline browser checks passed.");
    } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
