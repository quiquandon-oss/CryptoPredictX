from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import unittest


class SiteContractParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.info_targets = []
        self.info_panels = set()
        self.views = set()
        self.nav_views = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if "data-info" in attrs:
            self.info_targets.append(attrs["data-info"])
        if "info-panel" in attrs.get("class", "").split():
            self.info_panels.add(attrs.get("id"))
        if "view" in attrs.get("class", "").split() and attrs.get("id", "").startswith("view-"):
            self.views.add(attrs["id"].removeprefix("view-"))
        if "data-view" in attrs:
            self.nav_views.add(attrs["data-view"])


class SiteContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (Path(__file__).resolve().parents[1] / "site" / "index.html").read_text()
        cls.parser = SiteContractParser()
        cls.parser.feed(cls.html)

    def test_mobile_navigation_and_five_views_exist(self):
        expected = {"overview", "forecasts", "evidence", "system", "sources"}
        self.assertTrue('name="viewport"' in self.html)
        self.assertEqual(self.parser.views, expected)
        self.assertEqual(self.parser.nav_views, expected)
        self.assertIn("@media(max-width:720px)", self.html)
        self.assertIn(".mobile-nav{display:grid", self.html)

    def test_every_information_button_has_a_collapsed_panel(self):
        self.assertTrue(self.parser.info_targets)
        self.assertTrue(all(target in self.parser.ids for target in self.parser.info_targets))
        self.assertTrue(set(self.parser.info_targets).issubset(self.parser.info_panels))
        self.assertIn(".info-panel{display:none", self.html)
        self.assertIn(".info-panel.open{display:block}", self.html)
        self.assertIn('aria-expanded="false"', self.html)

    def test_only_approved_independent_models_are_displayed(self):
        self.assertIn('"C1-chronos3-tiny":"Chronos"', self.html)
        self.assertIn('"C2-timesfm2.5":"TimesFM 2.5"', self.html)
        self.assertNotIn("C3-chronos+timesfm-equal", self.html)
        self.assertIn("NO_PREDICTION", self.html)

    def test_page_reads_only_the_public_ledger_branch(self):
        self.assertEqual(self.html.count("https://"), 1)
        self.assertIn("raw.githubusercontent.com/quiquandon-oss/CryptoPredictX/ledger/summary.json", self.html)
        self.assertNotIn("api.openai.com", self.html)
        self.assertNotIn("api.anthropic.com", self.html)
        self.assertNotIn("cloudflareworkers.com", self.html)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_source_statuses(self):
        script = self.html.split("<script>")[1].split("</script>")[0]
        logic = script[: script.index("function selectView")]
        checks = r"""
const assert=require("assert"),now=Date.parse("2026-12-23T18:00:00Z");
const row=o=>({state:"row",row:{status:"OK",created_at:"2026-12-23T17:30:00Z",last_flow_date:"2026-12-22",snapshot_first_seen_utc:"2026-12-23T13:00:00Z",flow_1d_usd_m:12345.678,...o}});
const st=o=>etfSource("BTC",row(o),now).status;
assert.equal(st({}),"Received");
assert.equal(st({status:"SNAPSHOT_STALE"}),"Late");
assert.equal(st({created_at:"2026-12-23T15:59:00Z"}),"Late");
assert.equal(st({created_at:"2026-12-23T16:00:00Z"}),"Received");
assert.equal(st({last_flow_date:"2026-12-19"}),"Received");
assert.equal(st({last_flow_date:"2026-12-18"}),"Late");
assert.equal(st({created_at:"bad"}),"Unknown");
assert.equal(st({created_at:"2026-12-23T18:05:00Z"}),"Received");
assert.equal(st({created_at:"2026-12-23T18:05:01Z"}),"Unknown");
assert.equal(st({created_at:"2026-12-23T17:30:00"}),"Unknown");
assert.equal(st({created_at:"2026-12-23T17:30:00+00:00"}),"Unknown");
assert.equal(st({last_flow_date:"2026-12-23"}),"Received");
for(const d of ["2026-12-24","2026-02-30","2026-13-01","2026-2-3",20261222,null])assert.equal(st({last_flow_date:d}),"Unknown",String(d));
assert.equal(st({snapshot_first_seen_utc:"2026-12-24T00:00:00Z"}),"Unknown");
assert.equal(st({snapshot_first_seen_utc:null}),"Unknown");
for(const v of ["2026-02-30T00:00:00Z","2026-12-23T24:00:00Z","2026-12-23T18:05:01Z"])assert.equal(marketSource({last_bar:{end_utc:v}},now).status,"Unknown",v);
assert.equal(etfSource("LINK",{state:"none"},now).status,"No data yet");
assert.equal(etfSource("LINK",undefined,now).status,"Unknown");
assert.equal(marketSource({last_bar:{end_utc:"2026-12-23T16:00:00Z"}},now).status,"Received");
assert.equal(marketSource({last_bar:{end_utc:"2026-12-23T15:59:00Z"}},now).status,"Late");
assert.equal(marketSource(null,now).status,"Unknown");
const rows=sourceRows(null,{BTC:row({})},now);
assert.equal(rows.length,6);
assert.deepStrictEqual(rows.slice(4).map(r=>r.status),["Off","Off"]);
for(const src of RECEIPT_SOURCES){
 const on={...src,enabled:true},field=src.key==="foufi"?"first_seen_utc":"retrieved_at";
 const run={state:"row",row:{at:"2026-12-23T17:37:00Z",status:"ok"}};
 const at=ms=>({state:"row",run,row:{[field]:new Date(now-ms).toISOString(),validation:{status:"OK"}}});
 assert.equal(receiptSource(src,at(0),now).status,"Off");
 assert.equal(receiptSource(on,at(src.lateMs),now).status,"Received");
 assert.equal(receiptSource(on,at(src.lateMs+1000),now).status,"Late");
 assert.equal(receiptSource(on,at(-SKEW_MS),now).status,"Received");
 assert.equal(receiptSource(on,at(-SKEW_MS-1000),now).status,"Unknown");
 assert.equal(receiptSource(on,{state:"row",run,row:{[field]:"2026-02-30T00:00:00Z",validation:{status:"OK"}}},now).status,"Unknown");
 assert.equal(receiptSource(on,{state:"none",run:{state:"none"}},now).status,"No data yet");
 assert.equal(receiptSource(on,{state:"unknown"},now).status,"Unknown");
 assert.equal(receiptSource(on,{state:"row",row:{}},now).status,"Unknown");
}
const llama={...RECEIPT_SOURCES[0],enabled:true},good={retrieved_at:"2026-12-23T00:07:00Z",validation:{status:"OK"}};
const ran=(run,row=good)=>receiptSource(llama,{state:row?"row":"none",row,run:run&&{state:"row",row:run}},now);
assert.equal(ran({at:"2026-12-23T17:37:00Z",status:"ok"}).status,"Received");
const failedRun=ran({at:"2026-12-23T17:37:00Z",status:"failed"});
assert.equal(failedRun.status,"Problem");
assert.equal(failedRun.last,ran({at:"2026-12-23T17:37:00Z",status:"ok"}).last);
assert.equal(ran({at:"2026-12-23T17:37:00Z",status:"failed"},null).status,"Problem");
assert.equal(receiptSource(llama,{state:"unknown",run:{state:"row",row:{at:"2026-12-23T17:37:00Z",status:"failed"}}},now).status,"Problem");
assert.equal(ran({at:"2026-12-23T15:59:00Z",status:"ok"}).status,"Late");
for(const r of [{at:"2026-12-23T18:05:01Z",status:"ok"},{at:"bad",status:"failed"},{at:"2026-12-23T17:37:00Z",status:"x"},null])assert.equal(ran(r).status,"Unknown");
const okRun={state:"row",row:good,run:{state:"row",row:{at:"2026-12-23T17:07:30Z",status:"ok"}}};
const after=(collected,t=now)=>receiptSource(llama,okRun,t,utcMs(collected));
assert.equal(after("2026-12-23T17:07:00Z").status,"Received");
const lost=after("2026-12-23T17:37:00Z");
assert.equal(lost.status,"Problem");
assert.equal(lost.last,after("2026-12-23T17:07:00Z").last);
assert.equal(after("2026-12-23T17:37:00Z",Date.parse("2026-12-23T17:47:00Z")).status,"Received");
assert.equal(after("2026-12-23T17:37:00Z",Date.parse("2026-12-23T17:47:01Z")).status,"Problem");
assert.equal(after(undefined).status,"Received");
RECEIPT_SOURCES[0].enabled=true;
assert.equal(sourceRows({generated_at:"2026-12-23T17:37:00Z"},{},now,{defillama:okRun})[4].status,"Problem");
RECEIPT_SOURCES[0].enabled=false;
const bad={state:"row",run:{state:"row",row:{at:"2026-12-23T17:37:00Z",status:"ok"}},row:{retrieved_at:"2026-12-23T17:00:00Z",validation:{status:"PARTIAL"}}};
assert.equal(receiptSource({...RECEIPT_SOURCES[0],enabled:true},bad,now).status,"Problem");
assert(!rows.map(sourceCard).join("").includes("12345"));
assert(!sourceCard(etfSource("BTC",row({status:"<img>"}),now)).includes("<img>"));
assert.deepStrictEqual(ledgerMonths(Date.parse("2027-01-01T00:10:00Z")),["2027-01","2026-12"]);
(async()=>{
 const reply=(status,text)=>({status,ok:status<300,text:async()=>text});
 const run=async f=>{global.fetch=f;return(await latestEtfRow("BTC",now)).state;};
 global.fetch=async u=>reply(200,u.includes("/status/")?'{"at":"2026-12-23T17:37:00Z","status":"failed"}\n':JSON.stringify(good)+"\n");
 assert.equal(receiptSource(llama,await latestReceipt(llama,now),now).status,"Problem");
 assert.equal(await run(async()=>reply(404,"")),"none");
 assert.equal(await run(async()=>reply(500,"")),"unknown");
 assert.equal(await run(async()=>reply(200,"not json\n")),"unknown");
 assert.equal(await run(async()=>{throw new Error("offline")}),"unknown");
 assert.equal(await run(async u=>u.includes("2026-12")?reply(404,""):reply(200,'{"a":1}\n')),"row");
})().catch(e=>{console.error(e);process.exit(1)});
"""
        stub = "global.document={getElementById:()=>({})};\n"
        done = subprocess.run(["node", "-"], input=stub + logic + checks, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_every_register_source_has_a_row(self):
        register = (Path(__file__).resolve().parents[1] / "docs" / "QUI-66-PULSEWORKER-SOURCE-MATRIX.md").read_text()
        ids = set()
        for line in register.splitlines():
            if line.startswith("| `") and not line.startswith("| `GET"):
                ids.update(re.findall(r"`([^`]+)`", line.split("|")[1]))
        self.assertGreater(len(ids), 40)
        script = self.html.split("<script>")[1]
        block = script[script.index("const FIXED_SOURCES=[") : script.index("let etfLatest")]
        self.assertEqual(sorted(i for i in ids if f'"{i}"' not in block), [])
        for name in ("GDELT", "ReliefWeb", "ECB", "US Treasury", "Kraken", "UN News"):
            self.assertIn(name, block)
        for name in ("OKX", "Deribit"):  # owner decisions in the source matrix
            self.assertIn(f'["{name}","Excluded"', block)
        # Current owner decisions, 23 Dec 2026.
        for name, status in (
            ("FRED", '"Dropped"'),
            ("CoinGecko", '"Dropped"'),
            ("PulseWorker V1 and V2 references", '"Catalogue only"'),
            ("ECB", '"Not collected","Candidate'),
            ("US Treasury", '"Not collected","Candidate'),
        ):
            self.assertIn(f'["{name}",{status}', block)
        self.assertRegex(script, r'key:"defillama",name:"DeFiLlama stablecoins",enabled:false')


if __name__ == "__main__":
    unittest.main()
