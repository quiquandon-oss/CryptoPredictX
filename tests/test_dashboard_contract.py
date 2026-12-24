"""The browser part of the app page: an open page never keeps an old forecast, and a failed download keeps the last good data."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = (Path(__file__).resolve().parents[1] / "site/index.html").read_text(encoding="utf-8").split("<script>")[1].split("</script>")[0]

HARNESS = r"""
const vm=require("node:vm"),assert=require("node:assert/strict");
let live=null,asked=[],now=Date.parse("2026-12-24T15:40:00Z"),fetches=0,answer=null,reads=0,backup={workflow_runs:[]};
class TestDate extends Date{constructor(...a){super(...(a.length?a:[now]));}static now(){return now;}}
const els=new Map(),listeners={},timers={};
const el=id=>{if(!els.has(id)){const e={_h:"",writes:0,dataset:{},textContent:""};Object.defineProperty(e,"innerHTML",{get(){return this._h;},set(v){this._h=v;this.writes++;}});els.set(id,e);}return els.get(id);};
const f=()=>({call:"DOWN",probs:[.3,.5,.2],move_pct:-.6,prices:[1,2,3,4,5,6,7,8,9].map(x=>48000+x)});
const models=()=>({"1h":f(),"4h":f(),"24h":f()});
const good={generated_at:"2026-12-24T15:11:00Z",page:{prices:[],forecasts:{latest:{origin_utc:"2026-12-24T15:00:00Z",price:48000,models:{chronos:models(),timesfm:models()}}}}};
const box={Date:TestDate,URL,Intl,console,location:{hash:""},scrollTo(){},document:{visibilityState:"visible",getElementById:el,addEventListener:(n,c)=>{listeners[n]=c;}},window:{addEventListener:(n,c)=>{listeners[n]=c;}},setInterval:(c,ms)=>{timers[ms]=c;},
 fetch:async(url,o)=>{if(url.includes("hyperliquid")){asked.push(JSON.parse(o.body));if(!live)throw new Error("offline");return{ok:true,json:async()=>live};}if(url.includes("private-backup")){reads++;return{ok:backup!==500,status:403,json:async()=>backup};}fetches++;if(answer===null)throw new Error("offline");return{ok:answer!==500,status:answer===500?500:200,json:async()=>answer};}};
const settle=()=>new Promise(r=>setImmediate(()=>setImmediate(r))),app=()=>el("app").innerHTML;
(async()=>{
"""


def run(checks: str) -> None:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    code = HARNESS + checks.replace("START", "vm.runInNewContext(" + json.dumps(SCRIPT) + ",box);await settle();") + "\n})().catch(e=>{console.error(e);process.exit(1);});"
    done = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr[-1500:]


def test_an_open_page_drops_an_old_forecast_without_a_new_download():
    run(r"""answer=good;START
assert(app().includes("Slightly down"));assert.equal(fetches,1);
now+=3*3600000;timers[60000]();assert(app().includes("No forecast now")&&!app().includes("Slightly down"));assert.equal(fetches,1);""")


def test_the_page_is_not_written_again_when_nothing_changes():
    run(r"""answer=good;START
const n=el("app").writes;timers[60000]();assert.equal(el("app").writes,n);""")


def test_a_failed_download_keeps_the_last_data_and_the_next_one_repairs_it():
    run(r"""START
assert(app().includes("No data now"));
answer=good;listeners.visibilitychange();await settle();assert(app().includes("Slightly down"));
for(const bad of [null,500]){answer=bad;timers[300000]();await settle();assert(app().includes("Slightly down"));}
now+=3*3600000;timers[300000]();await settle();assert(app().includes("No forecast now"));assert.equal(fetches,5);""")


def test_the_backup_is_read_once_an_hour_and_a_failed_read_never_looks_good():
    run(r"""answer=good;backup=500;box.location.hash="#status/summary";START
assert(app().includes("Not known"));assert.equal(reads,1);
backup={workflow_runs:[{status:"completed",conclusion:"success",run_started_at:"2026-12-23T23:50:00Z",updated_at:"2026-12-24T00:10:00Z"}]};now+=300000;timers[300000]();await settle();assert(app().includes("Last good backup: 24 Dec")&&!app().includes("Not known"));assert.equal(reads,2);
timers[300000]();await settle();assert.equal(reads,2);
backup=500;now+=3600000;timers[300000]();await settle();assert.equal(reads,3);assert(app().includes("Last good backup: 24 Dec"));
backup={workflow_runs:[]};now+=3600000;timers[300000]();await settle();assert.equal(reads,4);assert(app().includes("No good backup found")&&app().includes("Missing"));""")


def test_the_live_price_is_read_every_minute_and_a_failure_keeps_the_last_prices():
    run(r"""answer=good;live=[{t:now-120000,c:"48100"},{t:now-30000,c:"48200"}];START
assert(app().includes("$48,200"));assert.equal(asked.length,1);assert.equal(asked[0].req.coin,"BTC");
now+=60000;live=null;timers[60000]();await settle();assert.equal(asked.length,2);assert(app().includes("$48,200"));
box.document.visibilityState="hidden";timers[60000]();await settle();assert.equal(asked.length,2);""")
