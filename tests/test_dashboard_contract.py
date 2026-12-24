from pathlib import Path
import json
import shutil
import subprocess
import unittest


PAGE = Path(__file__).resolve().parents[1] / "site" / "index.html"


class DashboardContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = PAGE.read_text(encoding="utf-8")

    def test_e1_is_visible_as_a_separate_model(self):
        self.assertIn('"E1-etf-flow":"ETF flows · E1"', self.html)
        self.assertIn('"E1-etf-flow","S1-raw-sources"];', self.html)
        self.assertNotIn('"C3-chronos+timesfm-equal"', self.html)

    def test_expired_or_missing_target_time_is_not_eligible(self):
        self.assertIn('typeof f.target_utc==="string"', self.html)
        self.assertIn('Number.isFinite(Date.parse(f.target_utc))', self.html)
        self.assertIn('Date.parse(f.target_utc)>nowMs', self.html)

    def test_e1_is_restricted_to_24h_for_forecasts_and_metrics(self):
        self.assertIn('(!DAY_ONLY.includes(f.model)||f.horizon==="24h")', self.html)
        self.assertIn('(!DAY_ONLY.includes(r.model)||r.horizon==="24h")', self.html)
        self.assertIn("function eligibleMetrics(s)", self.html)

    def test_dashboard_revalidates_cached_summary_without_refetching(self):
        self.assertIn("setInterval(revalidateRenderedSummary,60000)", self.html)
        self.assertIn('document.addEventListener("visibilitychange"', self.html)
        self.assertIn('window.addEventListener("focus",revalidateRenderedSummary)', self.html)
        self.assertIn("function revalidateRenderedSummary(){if(lastSummary)render(lastSummary);}", self.html)

    def test_javascript_forecast_and_refresh_behaviour(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is unavailable; static contract checks still run")
        script = self.html.split("<script>", 1)[1].split("</script>", 1)[0]
        checks = [
            "const base = Date.now();",
            "const forecast = (id, model, horizon, target, probs=[0.5, 0.3, 0.2]) => ({id, model, horizon, target_utc: new Date(target).toISOString(), probs});",
            "const sample = [forecast('e1-1h','E1-etf-flow','1h',base+30000),forecast('e1-4h','E1-etf-flow','4h',base+30000),forecast('e1-24h','E1-etf-flow','24h',base+30000),forecast('base-1h','B0-always-neutral','1h',base+30000),forecast('expired','C1-chronos3-tiny','1h',base-1000),forecast('out-of-range','B1-class-prior','1h',base+30000,[1.5,-0.5,0]),forecast('bad-sum','B2-persistence','1h',base+30000,[0.4,0.3,0.1])];",
            "assert.equal(eligible({latest:sample},base).map(f=>f.id).join(','),'e1-24h,base-1h');",
            "assert.equal(validProbabilities([1,0,0]),true);",
            "assert.equal(validProbabilities([1.5,-0.5,0]),false);",
            "assert.equal(validProbabilities([0.4,0.3,0.1]),false);",
            "const metrics=[{model:'E1-etf-flow',horizon:'1h'},{model:'E1-etf-flow',horizon:'24h'},{model:'C2-timesfm2.5',horizon:'4h'},{model:'C3-chronos+timesfm-equal',horizon:'24h'}];",
            "assert.equal(eligibleMetrics({metrics}).map(r=>r.model+':'+r.horizon).join(','),'E1-etf-flow:24h,C2-timesfm2.5:4h');",
            "const summary={asset:'BTC',generated_at:new Date(base).toISOString(),last_bar:{end_utc:new Date(base-60000).toISOString(),close:100},latest:[forecast('near-expiry','B0-always-neutral','1h',base+30000),forecast('e1','E1-etf-flow','24h',base+30000)],metrics:[],counts:{forecasts:2,resolved:0,pending:2}};",
            "render(summary);",
            "assert.ok(elements.get('overview-forecasts').innerHTML.includes('eligible model'));",
            "assert.equal(fetchCalls,1);",
            "now+=60000;intervalCallback();",
            "assert.ok(elements.get('overview-forecasts').innerHTML.includes('No eligible forecast'));",
            "assert.ok(elements.get('overview-forecasts').innerHTML.includes('Reload this page'));",
            "assert.equal(fetchCalls,1);",
            "const evidence=element('accuracy-tables'); evidence.scrollLeft=40; const evidenceWrites=evidence.innerHTMLWrites;",
            "render(summary); assert.equal(evidence.scrollLeft,40); assert.equal(evidence.innerHTMLWrites,evidenceWrites);",
            "now+=7200000;documentListeners.visibilitychange();",
            "assert.ok(elements.get('market-status').innerHTML.includes('STALE MARKET DATA'));",
            "assert.ok(elements.get('overview-forecasts').innerHTML.includes('NO_PREDICTION'));",
            "assert.equal(fetchCalls,1);",
            "windowListeners.focus();assert.equal(fetchCalls,1);",
        ]
        node_source = "\n".join([
            "const vm = require('node:vm');",
            "const assert = require('node:assert/strict');",
            "let now = Date.parse('2026-01-01T00:00:00Z');",
            "class TestDate extends Date { static now() { return now; } }",
            "const elements = new Map();",
            "function element(id) { if (!elements.has(id)) { const el={_html:'',textContent:'',scrollLeft:0,innerHTMLWrites:0,classList:{toggle(){}},setAttribute(){}}; Object.defineProperty(el,'innerHTML',{get(){return this._html;},set(v){this._html=v;this.innerHTMLWrites++;}}); elements.set(id,el); } return elements.get(id); }",
            "const documentListeners = {}, windowListeners = {};",
            "let intervalCallback = null, fetchCalls = 0;",
            "const sandbox = {assert:assert,Date:TestDate,document:{visibilityState:'visible',getElementById:element,querySelectorAll:()=>[],addEventListener:(n,cb)=>{documentListeners[n]=cb;}},window:{addEventListener:(n,cb)=>{windowListeners[n]=cb;}},fetch:()=>{fetchCalls++;return new Promise(()=>{});},setInterval:cb=>{intervalCallback=cb;return 1;},elements:elements,element:element,documentListeners:documentListeners,windowListeners:windowListeners}; Object.defineProperty(sandbox,'now',{get:()=>now,set:value=>{now=value;}}); Object.defineProperty(sandbox,'intervalCallback',{get:()=>intervalCallback}); Object.defineProperty(sandbox,'fetchCalls',{get:()=>fetchCalls});",
            "const htmlScript = " + json.dumps(script) + ";",
            "const checks = " + json.dumps("\n".join(checks)) + ";",
            "vm.runInNewContext(htmlScript + String.fromCharCode(10) + checks, sandbox);",
        ])
        completed = subprocess.run([node, "-e", node_source], capture_output=True, text=True, timeout=10)
        self.assertEqual(completed.returncode, 0, completed.stderr)


if __name__ == "__main__":
    unittest.main()
