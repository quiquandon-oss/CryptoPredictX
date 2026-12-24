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

    def test_mobile_navigation_and_six_views_exist(self):
        expected = {"overview", "forecasts", "evidence", "system", "news", "sources"}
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
const raw=o=>({id:"oil",provider:"Hyperliquid",group:"Macro",status:"ok",reason:"",last_data_utc:"2026-12-23T17:00:00Z",weight:0.4,...o});
const sum=(rows,o={})=>({last_bar:{end_utc:"2026-12-23T17:45:00Z"},sources:{checked_at:"2026-12-23T17:40:00Z",weights_at:"2026-12-23T00:10:00Z",etf_weight:0.1,rows,...o}});
const shown=(s,t=now)=>sourceRows(s,{BTC:row({})},t);
const rows=shown(sum([raw({}),raw({id:"sosovalue",status:"stale",reason:"No API key",last_data_utc:null,weight:null})]));
assert.deepStrictEqual(rows.map(r=>r.status),["OK","OK","STALE","STALE","OK","STALE","STALE","STALE"]);
assert.equal(rows[4].name,"Oil · Hyperliquid");
assert.equal(rows[5].note,"No API key");
assert(sourceCard(rows[4]).includes("Weight today: 40%")&&sourceCard(rows[1]).includes("Weight today: 10%")&&!sourceCard(rows[5]).includes("Weight"));
assert(sourceList(rows,sum([])).includes("3 OK · 5 stale"));
// A status that stops coming, is broken, or has an unexpected word is never OK.
assert.equal(shown(sum([raw({})]),now+2*HOUR)[4].status,"STALE");
for(const s of [null,{},{sources:{checked_at:"2026-12-23T17:40:00Z",error:"HTTP 503",rows:[]}},sum([raw({status:"fine"})]),sum([raw({})],{checked_at:"bad"}),sum([raw({})],{checked_at:"2026-12-23T18:05:01Z"})])assert.equal(shown(s)[4].status,"STALE");
assert(shown({sources:{error:"HTTP 503"}})[4].note==="HTTP 503");
assert(!sourceCard(shown(sum([raw({id:"<img>",reason:"<img>",status:"stale"})]))[4]).includes("<img>"));
assert(!rows.map(sourceCard).join("").includes("12345"));
assert(!sourceCard(etfSource("BTC",row({status:"<img>"}),now)).includes("<img>"));
// News: both writers are always listed; text is escaped; a late check is never OK.
const part=o=>({score:0.5,weight:25,own_weight:0,confidence:0.6,links:["https://www.example.com/a"],facts:["Fact"],...o});
const recap=o=>({status:"ok",posted_at:"2026-12-23T06:30:00Z",totals:{BTC:-0.3,ETH:0,SOL:0,LINK:0,HYPE:0.5},events:[],sections:{crypto:part({}),macro:part({}),micro:part({}),geopolitics:part({})},coins:{ETH:part({}),SOL:part({}),LINK:part({}),HYPE:part({})},...o});
const news=(rows,o={})=>({news:{checked_at:"2026-12-23T17:40:00Z",rows,...o}});
let n=newsRows(news([{source:"chatgpt",status:"ok",reason:"",recap:recap({})},{source:"grok",status:"stale",reason:"Linear key is not set",recap:null}]),now);
assert.deepStrictEqual(n.map(r=>[r.id,r.status,r.note]),[["chatgpt","OK",""],["grok","STALE","Linear key is not set"]]);
assert(newsCard(n[0]).includes("−0.30")&&newsCard(n[0]).includes("+0.50")&&newsCard(n[1]).includes("Linear key is not set"));
assert.deepStrictEqual(newsRows(null,now).map(r=>r.note),["No recap received yet","No recap received yet"]);
assert.equal(newsRows(news([{source:"chatgpt",status:"ok",recap:recap({})}]),now+2*HOUR)[0].status,"STALE");
const bad=recap({});bad.sections.crypto=part({facts:["<img src=x>"],links:["javascript:alert(1)","https://a.example/\"onclick=x","not a link"]});bad.events=[{time_utc:"2026-12-24T08:00:00Z",name:"<b>x</b>"}];
const html=newsCard({name:"X",status:"OK",note:"",recap:bad});
assert(!html.includes("<img")&&!html.includes("<b>x")&&!html.includes("javascript:")&&!html.includes('"onclick'));
assert(newsCard({name:"X",status:"STALE",note:"n",recap:{status:"failed",posted_at:"2026-12-23T06:30:00Z"}}).includes("STALE"));
assert.deepStrictEqual(ledgerMonths(Date.parse("2027-01-01T00:10:00Z")),["2027-01","2026-12"]);
(async()=>{
 const reply=(status,text)=>({status,ok:status<300,text:async()=>text});
 const run=async f=>{global.fetch=f;return(await latestEtfRow("BTC",now)).state;};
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

    def test_every_signal_source_has_a_name(self):
        from models.raw_sources import SIGNALS

        names = self.html[self.html.index("const SOURCE_NAMES={") :].split("}", 1)[0]
        self.assertEqual([s for s in SIGNALS if f"{s}:" not in names], [])


if __name__ == "__main__":
    unittest.main()
