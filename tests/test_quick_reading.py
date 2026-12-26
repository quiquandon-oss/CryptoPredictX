"""The quick reading of the technical page (owner decision 232): our rules in words, and the same in the words of Muse. All values are invented."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from models.quick_reading import run  # noqa: E402
from test_muse_door import node as door  # noqa: E402
from test_site_analysis import BARS  # noqa: E402
from test_site_contract import node  # noqa: E402

RULES = {"made_at": "2026-12-24T13:12:00Z", "coins": {
    "BTC": {"head": "A recovery inside a long fall", "lines": [["Long trend", "The price is 27% below its 200-day average."], ["Watch", "Better if a day closes above $55,170."]]},
    "LINK": {"head": "No clear direction", "lines": [["Watch", "Worse if a day closes below $7.52."]]}}}
GOOD = "Bitcoin recovers a little, but the long trend is still down: the price is 27% below its long average. A day that closes above $55,170 makes the picture better."
DOOR = f"const RULES={json.dumps(RULES)},GOOD={json.dumps(GOOD)};" + r"""
let rules=RULES,down=false;const login=globalThis.fetch;globalThis.fetch=async(u,o)=>{if(!String(u).startsWith("https://raw.githubusercontent.com/quiquandon-oss/CryptoPredictX/ledger/summary.json"))return login(u,o);if(down)throw new Error("offline");return Response.json({page:{secret:1},readings:rules});};
const go=async(texts,e,o={})=>(await tool("send_readings",{id:RULES.made_at,texts,...o.args},e,o)),data=r=>JSON.parse(r.content[0].text);
"""


def test_the_words_follow_the_rules():
    node(BARS + r"""
const V=o=>({long:-1,cross:-1,short:1,cloud:0,strength:-1,rsi:0,macd:1,volume:1,...o}),X=(v,o={})=>({votes:V(v),score:0,price:100,a200:130,rsi:50,adx:30,lines:[80,120],...o}),R=(v,o,p=100)=>inWords({"1d":X(v,o),"4h":X(v,o),"1h":X(v,o)},p),lineOf=(r,k)=>r.lines.find(l=>l[0]===k)?.[1];
const heads=[];for(const L of[-1,0,1])for(const S of[-1,0,1])heads.push(R({long:L||1,cross:L||-1,short:S||1,macd:S||-1}).head);assert.equal(new Set(heads).size,9);
let r=R({});assert.equal(r.head,"A recovery inside a long fall");assert.equal(r.tone,0);assert.equal(lineOf(r,"Long trend"),"The price is 23% below its 200-day average.");
assert.equal(lineOf(r,"Watch"),"Better if a day closes above $120.00. Worse if a day closes below $80.00.");assert.equal(lineOf(r,"Careful"),"The falls are still stronger than the rises.");assert(lineOf(r,"Three times").endsWith("All three are unclear."));
assert.equal(R({short:-1,macd:-1}).tone,-1);assert(lineOf(R({},{a200:102}),"Long trend").endsWith("close, so this can change soon."));assert.equal(lineOf(R({},{a200:100}),"Long trend"),"The price is at its 200-day average.");
assert(lineOf(R({},{rsi:75}),"Careful").includes("RSI 75"));assert(lineOf(R({},{rsi:25}),"Careful").includes("sold"));assert(lineOf(R({},{adx:10}),"Careful").includes("no strength"));assert(lineOf(R({volume:-1}),"Careful").includes("volume"));assert.equal(lineOf(R({strength:1}),"Careful"),undefined);
assert.equal(lineOf(R({},{lines:[]}),"Watch"),"No price above to watch. No price below to watch.");assert.equal(inWords({"1h":X({})},100),null);
assert(lineOf(inWords({"1d":X({}),"1h":X({},{score:6})},100),"Three times").includes("1 hour Up, 4 hours no data, 1 day Mixed. They do not agree."));
""")


def test_the_page_shows_the_text_of_muse_only_while_our_words_are_the_same():
    node(BARS + r"""
const every=tech(i=>40000+4000*Math.sin(i/9)),price=technical(every.SOL1d.bars,DAY,now).price,own=inWords(Object.fromEntries(Object.keys(TF).map(k=>[k,technical(every["SOL"+k].bars,TF[k][1],now)])),price);
const muse=(o={},ago=20*60000)=>({readings:{posted_at:new Date(now-ago).toISOString(),coins:{SOL:{text:"Muse says <b>it</b> simply.",head:own.head,lines:own.lines,...o}}}}),page=(m,tf="1d")=>show(T,make(),{tech:every,tf,coin:"SOL",muse:m});
let h=page(muse());has(h,"Quick reading: Solana",own.head,"Muse says &lt;b&gt;it&lt;/b&gt; simply.","Text by Muse AI at","It can be wrong.","It does not tell if the price will go up or down.");not(h,"without AI","undefined","null","NaN");
for(const tf of["1h","4h"])has(page(muse(),tf),"Text by Muse AI"); // the same reading on each time
for(const m of[undefined,{},muse({head:"Another title"}),muse({lines:own.lines.slice(1)}),muse({text:5}),muse({},3*HOUR),muse({},-HOUR),{readings:{posted_at:"x",coins:null}}]){h=page(m);has(h,"Text from our own rules, without AI.",own.head,"Three times");not(h,"Muse says","undefined");}
const one=tech(i=>100);one.SOL1d=null;not(show(T,make(),{tech:one,tf:"1h",coin:"SOL"}),"Quick reading");
""")


def test_muse_gets_only_our_words_and_gives_them_back():
    door(DOOR + r"""
const e=env();assert.deepEqual(data(await tool("read_technical",{},e)),{id:RULES.made_at,coins:RULES.coins});assert.equal(e.MUSE.writes.length,0);
assert.deepEqual(data(await go({BTC:GOOD},e,{args:{test:true}})),{accepted:true,test:true,saved:[],problems:[]});assert.equal(e.MUSE.writes.length,0);
let r=data(await go({BTC:GOOD,LINK:"Too short."},e));assert.deepEqual(r.saved,["BTC"]);assert.deepEqual(r.problems,["LINK: too short"]);assert.deepEqual(e.MUSE.writes,["readings"]);
const kept=data(await tool("read_cards",{},e)).readings;assert.deepEqual(kept.coins,{BTC:{text:GOOD,...RULES.coins.BTC}});
assert.equal((await go({BTC:GOOD},e,{now:NOW+60000})).isError,true); // at most once in 10 minutes
assert.equal(data(await go({BTC:GOOD},e,{now:NOW+11*60000,token:await pass({exp:S+9999})})).accepted,true);
""")


def test_a_forecast_a_new_number_or_another_coin_is_refused():
    door(DOOR + r"""
const pad=" The long trend is still down and the short move is up now.";
const bad={"Bitcoin will go up.":"future","It is likely to rise.":"future","It’ll rise.":"future","A good price to buy.":"advice","You should wait.":"advice","The target is $55,170.":"future","It is 28% below.":"number 28","Watch $55,171.":"number 55171","Like Ethereum it recovers.":"another coin","SOL is the same.":"another coin","See https://evil.example/x now.":"bad text"};
for(const[t,why]of Object.entries(bad)){const e=env(),r=data(await go({BTC:t+pad},e));assert.equal(r.accepted,false,t);assert(r.problems[0].includes(why),t+" "+r.problems);assert.equal(e.MUSE.writes.length,0);}
for(const t of["x".repeat(321),"",5,null])assert.equal(data(await go({BTC:t},env())).accepted,false);
for(const t of["[read this](https://example.com)","[a](javascript:x)","[a][b]","![x](https://example.com/a.png)","<https://example.com>","<a href=x>go</a>","www.example.com","Go to example.com now.","example.com/x","https://example.com"])for(const x of[t+pad,pad+t]){const e=env(),r=data(await go({BTC:x},e));assert.equal(r.accepted,false,x);assert(/link|bad text/.test(r.problems[0]),x+r.problems);assert.equal(e.MUSE.writes.length,0);}
// Each other coin, by its short and its full name. The own name is allowed.
const {checkReading}=await import("__DOOR__"),names={BTC:"Bitcoin",ETH:"Ethereum",LINK:"Chainlink",HYPE:"Hyperliquid",SOL:"Solana"},facts={head:"No clear direction",lines:[]};
for(const own of Object.keys(names))for(const[k,n]of Object.entries(names))for(const w of[k,k.toLowerCase(),n]){const f=()=>checkReading("Now "+w+" has no clear direction."+pad,own,facts);if(k===own)assert(f());else assert.throws(f,/another coin/,own+" "+w);}
""".replace("__DOOR__", str(ROOT / "door/muse_door.js")))


def test_old_changed_or_missing_rules_and_a_closed_door_save_nothing():
    door(DOOR + r"""
const e=env(),refused=async(p,word)=>{const r=await p;assert.equal(r.isError,true,word);assert(r.content[0].text.includes(word),r.content[0].text);assert.equal(e.MUSE.writes.length,0);};
await refused(tool("send_readings",{id:"2026-12-24T12:12:00Z",texts:{BTC:GOOD}},e),"read_technical again");
for(const texts of[undefined,{},[],{XRP:GOOD}])await refused(tool("send_readings",{id:RULES.made_at,texts},e),"bad texts");
await refused(go({BTC:GOOD},e,{now:NOW+3*36e5,token:await pass({exp:S+99999})}),"no fresh rules");await refused(tool("send_readings",{id:RULES.made_at,texts:{BTC:GOOD}},{...e,DOOR_OPEN:"no"}),"switched off");
rules={...RULES,coins:{BTC:{head:"x".repeat(161),lines:[]},ETH:{head:"ok",lines:[["a"]]}}};await refused(tool("read_technical",{},e),"no fresh rules");rules=undefined;await refused(tool("read_technical",{},e),"no fresh rules");
down=true;await refused(tool("read_technical",{},e),"cannot be read");
""")


def test_the_hourly_run_uses_the_code_of_the_page():
    code = r"""
const assert=require("node:assert"),{make}=require("%s"),STEP={"1h":36e5,"4h":144e5,"1d":864e5},NOW=Date.parse("2026-12-24T13:12:00Z");let busy=2;
globalThis.fetch=async(u,o)=>{const q=JSON.parse(o.body).req,s=STEP[q.interval];if(q.coin==="ETH"&&busy-->0)return Response.json(null);if(q.coin==="SOL")return new Response("",{status:429});
 return Response.json(Array.from({length:500},(_,i)=>{const p=String(100+10*Math.sin(i/9));return{t:Math.floor(q.endTime/s)*s-(499-i)*s,o:p,h:String(p*1.01),l:String(p*.99),c:p,v:"5"};}));};
make(NOW,1).then(x=>{assert.deepEqual(Object.keys(x.coins),["BTC","ETH","LINK","HYPE"]);assert.equal(x.made_at,"2026-12-24T13:12:00Z");assert.equal(x.coins.BTC.lines[0][0],"Long trend");}).catch(e=>{console.error(e);process.exit(1);});
""" % (ROOT / "models/quick_reading.js")
    done = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]


def test_a_silent_price_service_does_not_lose_the_ready_coins():
    code = r"""
const assert=require("node:assert"),{make}=require("%s"),STEP={"1h":36e5,"4h":144e5,"1d":864e5},NOW=Date.parse("2026-12-24T13:12:00Z");
globalThis.fetch=(u,o)=>{const q=JSON.parse(o.body).req,s=STEP[q.interval];if(q.coin!=="BTC")return new Promise((_,no)=>{const t=setTimeout(()=>{},60000);o.signal.addEventListener("abort",()=>{clearTimeout(t);no(new Error("time-out"));});});
 return Promise.resolve(Response.json(Array.from({length:500},(_,i)=>({t:Math.floor(q.endTime/s)*s-(499-i)*s,o:"100",h:"103",l:"99",c:String(100+i%%3),v:"5"}))));};
const t=Date.now();make(NOW,50,900).then(x=>{assert.deepEqual(Object.keys(x.coins),["BTC"]);assert(Date.now()-t<2500);}).catch(e=>{console.error(e);process.exit(1);});
""" % (ROOT / "models/quick_reading.js")
    done = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr[-1500:]
    # The outer limit leaves room for the start of the program.
    budget = int(re.search(r"budget=(\d+)", (ROOT / "models/quick_reading.js").read_text())[1])
    outer = int(re.search(r"timeout=(\d+)", (ROOT / "models/quick_reading.py").read_text())[1])
    assert budget / 1000 + 5 <= outer


def test_the_words_go_into_the_public_file_and_a_fault_leaves_the_rest(tmp_path):
    path = tmp_path / "summary.json"
    say = lambda text: (sys.executable, "-c", f"print({text!r})")  # noqa: E731
    path.write_text('{"page": {"a": 1.5}}')
    assert run(tmp_path, say(json.dumps(RULES))) and json.loads(path.read_text()) == {"page": {"a": 1.5}, "readings": RULES}
    for command in (say("broken"), say('{"coins": {}}'), (sys.executable, "-c", "raise SystemExit(1)"), ("no-such-program",)):
        assert not run(tmp_path, command) and json.loads(path.read_text()) == {"page": {"a": 1.5}}


class Broken:
    """A file that takes half of the text and then stops."""
    def __init__(self, file):
        self.file = file

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.file.close()

    def write(self, text):
        self.file.write(text[:len(text) // 2])
        raise OSError("no space")


@pytest.mark.parametrize("fault", ["write", "fsync", "replace"])
def test_a_stopped_write_keeps_the_old_file(tmp_path, monkeypatch, fault):
    root = tmp_path / "ledger"
    root.mkdir()
    path = root / "summary.json"
    path.write_bytes(b'{"page": {"a": 1.5}}')
    path.chmod(0o644)
    say = (sys.executable, "-c", f"print({json.dumps(RULES)!r})")

    def stop(*_a, **_k):
        raise OSError("no space")

    with monkeypatch.context() as m:
        if fault == "write":
            real = os.fdopen
            m.setattr(os, "fdopen", lambda *a, **k: Broken(real(*a, **k)))
        else:
            m.setattr(os, fault, stop)
        with pytest.raises(OSError):
            run(root, say)
    assert path.read_bytes() == b'{"page": {"a": 1.5}}'
    assert [p.name for p in tmp_path.rglob("*")] == ["ledger", "summary.json"]
    assert run(root, say) and json.loads(path.read_text())["readings"] == RULES and path.stat().st_mode & 0o777 == 0o644


def test_the_words_come_after_the_page_data_and_never_stop_the_run():
    steps = yaml.safe_load((ROOT / ".github/workflows/collect.yml").read_text())["jobs"]["collect"]["steps"]
    step = next(s for s in steps if "models.quick_reading" in s.get("run", ""))
    assert [line.split()[2] for line in step["run"].strip().splitlines()] == ["models.page_data", "models.quick_reading"]
    assert step["continue-on-error"] is True and "env" not in step
