"""The technical page and the stocks page (owner decisions 222 and 224). All prices are invented."""
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from research.technical_signs import signs  # noqa: E402
from test_dashboard_contract import run  # noqa: E402
from test_site_contract import node  # noqa: E402

BARS = r"""
const bars=(f,n=500,step=DAY,end=Math.floor(now/step)*step)=>Array.from({length:n},(_,i)=>{const p=f(i),q=f(i-1);return[end-(n-i)*step,q,Math.max(p,q)*1.01,Math.min(p,q)*.99,p,100+i%7];});
const rise=i=>100*1.004**i*(1+.01*Math.sin(i)),tech=(f,o={})=>Object.fromEntries(COINS.flatMap(c=>Object.entries(TF).map(([k,v])=>[c+k,{at:now,bars:bars(f,500,v[1])}]))),T="analysis/technical";
"""


def invented(seed: int, days: int = 400) -> list[list[float]]:
    r, p, out = random.Random(seed), 100.0, []
    for i in range(days):
        q, p = p, p * math.exp(r.gauss(0, 0.03) + 0.004 * math.sin(i / 40 + seed))
        out.append([i * 86_400_000, q, max(p, q) * (1 + r.random() * .02), min(p, q) * (1 - r.random() * .02), p, r.random() * 100])
    return out


def test_the_page_gives_the_same_signs_as_the_tested_rule():
    cases = [(b, signs(b)[-1]) for b in map(invented, range(40))]
    assert all(len({c[1][k] for c in cases}) > 1 for k in cases[0][1])  # each sign has more than one answer in the cases
    node(f"for(const[b,want]of {json.dumps(cases)})assert.deepStrictEqual(technical(b,DAY,b.at(-1)[0]+DAY+1).votes,want);")


def test_a_list_with_a_fault_or_an_old_end_gives_no_answer():
    node(BARS + r"""
const ok=bars(rise);assert.equal(technical(ok,DAY,now).votes.long,1);
for(const f of[b=>b.splice(300,1),b=>{b[9][4]=NaN;},b=>{b[9][3]=0;},b=>{b[9][2]=b[9][3]/2;},b=>{b[9][4]=0;},b=>{b[9][1]=b[9][2]*2;},b=>{b[9][4]=b[9][3]*.9;},b=>{b[9][5]=-1;},b=>b.splice(0,300),b=>b.splice(-4)]){const b=structuredClone(ok);f(b);assert.equal(technical(b,DAY,now),null,String(f));}
assert.equal(technical(null,DAY,now),null);assert.equal(technical([],DAY,now),null);
// The bar that still runs does not count.
const open=[...ok,[Math.floor(now/DAY)*DAY,1,9e9,.1,5,1]];assert.deepStrictEqual(technical(open,DAY,now).votes,technical(ok,DAY,now).votes);
""")


def test_the_technical_page_describes_and_never_promises():
    node(BARS + r"""
let h=show(T,make(),{tech:tech(rise),tf:"1d"});has(h,">Up</div>","It does not predict.","55% of cases","The last 3 months","RSI","MACD","Ichimoku","Bollinger","All coins now","Bitcoin, last close");not(h,"NaN","undefined","null");
h=show(T,make(),{tech:tech(i=>1e4/rise(i)),tf:"4h",coin:"SOL",live:{SOL:[[now-60000,20]]}});has(h,">Down</div>","Solana now","periods of 4 hours","$20.00");not(h,"NaN","undefined");
h=show(T,make(),{tech:tech(i=>100),tf:"1h"});has(h,">Mixed</div>");not(h,"NaN","undefined","Infinity"); // no move at all
has(show(T,make(),{tech:{}}),"Loading prices");has(show(T,make(),{tech:{BTC1d:null}}),"No Bitcoin prices now");has(show(T,make(),{}),"Loading prices");
const one=tech(rise);one.ETH1h=null;has(show(T,make(),{tech:one,tf:"1d"}),'<span class="">—</span>');
assert.deepStrictEqual(route("#overview/levels"),{page:"analysis",sub:"levels"}); // an old link
""")


def test_the_readings_and_four_graphs_of_v2():
    node(BARS + r"""
const at=(f,n=500)=>pulse(technical(bars(f,n),DAY,now)),up=at(rise),down=at(i=>1e4/rise(i)),calm=at(()=>100);
assert.deepStrictEqual([up.trend[1],down.trend[1]],["u","d"]);assert(up.trend[0].startsWith("Up")&&down.trend[0].startsWith("Down"));
assert.equal(calm.trend[0],"No clear trend");assert.equal(calm.speed[0],"Flat");assert(calm.pos.every(x=>x===null));assert.equal(calm.calm,"Low"); // no move at all is never "High"
// Moves that are always the same size: the middle, not "High". Very small prices stay finite and keep their digits.
assert.equal(at(i=>100+(i&1)).calm,"Normal");const tiny=at(i=>1e-5*(1+.1*Math.sin(i)));for(const k of["e12","e26","macd","slow","hist","top","low","pos","mom"])assert(tiny[k].every(finite),k);
assert.deepStrictEqual([tinyUsd(.00456),tinyUsd(.5),tinyUsd(0),tinyUsd(12.345),tinyUsd(4567)],["$0.0046","$0.50","$0.00","$12.35","$4,567"]);
const small=show(T,make(),{tech:tech(i=>1e-5*(1+.1*Math.sin(i)))});assert(/momentum 10<.*?\$0\.0000\d/i.test(small));not(small,"NaN","Infinity","undefined");

for(const k of["t","close","e12","e26","macd","slow","hist","top","low","pos","mom"])assert.equal(up[k].length,120,k);
// The formulas, one by one, on the last bar.
const c=bars(rise).map(b=>b[4]),w=c.slice(-20),m=w.reduce((a,b)=>a+b)/20,sd=Math.sqrt(w.reduce((a,b)=>a+(b-m)**2,0)/20),near1=(a,b)=>assert(Math.abs(a-b)<1e-6*Math.abs(b)+1e-9,a+" "+b);
near1(up.top[119],m+2*sd);near1(up.low[119],m-2*sd);near1(up.pos[119],(c.at(-1)-m+2*sd)/(4*sd));near1(up.mom[119],c.at(-1)-c.at(-11));near1(up.hist[119],up.macd[119]-up.slow[119]);near1(up.macd[119],up.e12[119]-up.e26[119]);
const wild=at(i=>100*(1+(i>488?.05:.002)*Math.sin(i*2))),still=at(i=>100*(1+(i>470?.0005:.03)*Math.sin(i*2)));assert.equal(wild.calm,"High");assert.equal(still.calm,"Low");
for(const coin of["BTC","HYPE"])for(const tf of Object.keys(TF))for(const view of Object.keys(VIEW))for(const f of[rise,i=>1e4/rise(i),()=>100,i=>.01*(1+.1*Math.sin(i))]){
 const h=show(T,make(),{tech:tech(f),tf,coin,view});has(h,"Readings","RSI 14","Bollinger %B","Four views: the last 3 months",VIEW[view][1],'data-view="'+view+'"');not(h,"NaN","undefined","Infinity");}
has(show(T,make(),{tech:tech(rise),view:"constructor"}),VIEW.trend[1]);""")


def test_the_graph_has_six_periods():
    node(BARS + r"""
const[zb,big]=[(c,k)=>{const[,,,s,n]=ZOOM[k];return{at:now,bars:bars(rise,n?n+200:300,s)};},tech(rise)];
const hist=Object.fromEntries(Object.keys(ZOOM).map(k=>["BTC"+k,zb("BTC",k)]));
for(const[k,[label,title,,,n]]of Object.entries(ZOOM)){const h=show(T,make(),{tech:big,hist,zoom:k});has(h,'data-zoom="'+k+'"',">"+label+"<",title);not(h,"NaN","undefined","null","Loading prices","No prices for this period");
 assert.equal(h.split('aria-label="'+title+'"')[1].split("</svg>")[0].split("<rect x=").length-2,n||300);} // one candle each, plus the clip frame
has(show(T,make(),{tech:big}),"The last 3 months");has(show(T,make(),{tech:big,zoom:"constructor"}),"The last 3 months");
has(show(T,make(),{tech:big,zoom:"1y",hist:{}}),"Loading prices",">8 signs:".slice(1));
const hole=zb("BTC","1w");hole.bars.splice(9,1);for(const x of[null,hole])has(show(T,make(),{tech:big,zoom:"1w",hist:{BTC1w:x}}),"No prices for this period");
// A young coin: the graph shows what there is, and an average starts only with enough candles.
const h=show(T,make(),{tech:big,zoom:"all",hist:{BTCall:{at:now,bars:bars(rise,30,7*DAY)}}});has(h,"All prices",'stroke="#22d9f5" stroke-width="2"');not(h,'stroke="#ffbf5a" stroke-width="2"',"NaN");
""")


def test_the_prices_of_a_period_are_read_only_when_it_is_chosen():
    run(r"""answer=good;live=[{t:now-36e5,o:"1",h:"1",l:"1",c:"1",v:"1"}];START
const more=async()=>{for(let i=0;i<12;i++)await settle();},n=iv=>asked.filter(q=>q.req?.interval===iv).length,tap=async zoom=>{listeners.click({target:{closest:()=>({dataset:{zoom}})}});await more();};
box.location.hash="#analysis/technical";listeners.hashchange();await more();assert.equal(n("3d")+n("1w")+n("2h")+n("8h"),0);
await tap("1y");assert.equal(n("3d"),1);await tap("all");assert.equal(n("1w"),1);await tap("1y");assert.equal(n("3d"),1);await tap("3m");assert.equal(n("3d")+n("1w"),2);""")


def test_the_four_views_follow_the_period_of_the_price_graph():
    node(BARS + r"""
const prices=(zoom,n)=>{const[,,iv,step,count]=ZOOM[zoom],x={at:now,bars:bars(rise,n||(count||300)+ZOOM_WARM,step)};return zoomShared(zoom)&&!n?{tech:{...tech(rise),["BTC"+iv]:x},zoom}:zoomShared(zoom)?{tech:{...tech(rise),["BTC"+iv]:x},zoom}:{tech:tech(rise),hist:{["BTC"+zoom]:x},zoom};};
const fourViews=h=>{const a=h.indexOf("Four views:");return h.slice(a,h.indexOf("One point is",a)+400);};
for(const[zoom,[,title,,,,word]]of Object.entries(ZOOM))for(const view of Object.keys(VIEW)){
 const h=show(T,make(),{...prices(zoom),view});has(h,"Four views: "+title.toLowerCase(),'data-zoom="'+zoom+'"',"One point is "+(/^\d/.test(word)?word:"1 "+word),VIEW[view][1]);not(fourViews(h),"NaN","undefined","Infinity","null","Loading","No prices");}
// A very young coin: "All" draws from its second price and gives the first date.
for(const n of[2,3,19,20,34])for(const view of Object.keys(VIEW)){
 const o=prices("all",n),h=show(T,make(),{...o,view}),first=fmt(o.hist.BTCall.bars[0][0],{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"});
 has(h,"Since "+first);not(fourViews(h),"NaN","undefined","Infinity","null","No prices");assert.equal((fourViews(h).match(/y="197"/g)||[]).length,n>3?4:2);}
assert.equal(curves(bars(rise,40),40).top[18],null);assert(finite(curves(bars(rise,40),40).top[19]));assert.equal(curves(bars(rise,40),40).mom[9],null);
has(fourViews(show(T,make(),{...prices("all",1),zoom:"all"})),"No prices for this period now");
has(fourViews(show(T,make(),{tech:tech(rise),hist:{},zoom:"1y"})),"Loading prices");
""")


def test_prices_to_watch_are_on_the_right_side_and_close_ones_are_one():
    node(r"""
const flat=Array.from({length:180},(_,i)=>[i,100,101,99,100,1]);flat[40][2]=120;flat[80][2]=120.5;flat[60][3]=80;
const L=turns(flat,1);assert(L.includes(120.25)&&L.includes(80));const w=watched([80,90,99.9,110,120,130],100);assert.deepStrictEqual(w,{above:[110,120],below:[90,80]});
""")


STOCKS = r"""
const rows=(f,step=4*HOUR,n=184)=>Array.from({length:n},(_,i)=>[now-(n-1-i)*step,100+f*i/180*100/1]);
const S=(o={})=>({at:now,series:{BTC:rows(-.1),ANTH:rows(.9),...Object.fromEntries(Object.keys(STOCKS).map(k=>[k,rows(.08)])),...o}}),P="news/stocks",page=(s,ui={})=>show(P,make(),{span:"month",stocks:{month:s},...ui});
"""


def test_the_stocks_page_compares_from_the_same_start():
    node(STOCKS + r"""
let h=page(S());has(h,"The stocks did better than Bitcoin","9 stocks","Anthropic is not in this average","SpaceX","All lines start at 0%","does <b>not</b> change the forecast");not(h,"NaN","undefined","No price now");
const x=compare(S().series,"month");for(const k of["mean","btc","anth"])assert.equal(x[k][0],0);assert(Math.abs(x.mean.at(-1)-8)<.3&&Math.abs(x.btc.at(-1)+10)<.3&&x.anth.at(-1)>80);assert.equal(x.T.length,181);
has(page(S({BTC:rows(.5)})),"Bitcoin did better");has(page(S({BTC:rows(.08)})),"moved almost the same");
// A company without a price, without a start or with an old price is left out and named.
h=page(S({ANTH:[],TSLA:rows(.08).slice(90),AAPL:rows(.08).slice(0,100)}));has(h,"7 stocks","No price now: Apple, Tesla, Anthropic");not(h,"Anthropic is not in","NaN");
for(const s of[S({TSLA:[],AAPL:[],META:[]}),S({BTC:[]}),{...S(),at:now-3*HOUR},null])has(page(s),"No stock prices now");
has(show(P,make(),{}),"Loading prices");has(page(undefined,{stocks:{}}),"Loading prices");
// 1 year and All: Anthropic starts on its own first day; a stock that is too young is left out of the average.
const D=(f,n)=>rows(f,DAY,n),L=(o={})=>({at:now,series:{BTC:D(-.1,800),ANTH:D(.9,100),...Object.fromEntries(Object.keys(STOCKS).map(k=>[k,D(.08,400)])),AVGO:D(.08,200),...o}});
for(const[span,len]of[["year",366],["all",400]]){const x=compare(L().series,span);assert.equal(x.T.length,len);assert.equal(x.have.length,8);assert.equal(x.each.AVGO,null);assert.equal(x.anth[0],null);assert.equal(x.anth[len-100],0);
 const h=show(P,make(),{span,stocks:{[span]:L()}});has(h,"8 stocks","No price for the whole time: Broadcom","The white and orange lines start at 0%","Anthropic starts at 0% on",">1Y<",">All<");not(h,"NaN","undefined","null");}
assert.equal(compare(L({TSLA:[],AAPL:[],META:[]}).series,"all"),null);
""")


def test_prices_are_read_only_on_their_page_and_only_when_a_bar_has_ended():
    run(r"""answer=good;live=[{t:now-36e5,o:"1",h:"1",l:"1",c:"1",v:"1"}];START
const n=()=>asked.filter(q=>["1h","4h","1d"].includes(q.req?.interval)).length,st=()=>asked.filter(q=>q.req?.coin.includes(":")).length,more=async()=>{for(let i=0;i<12;i++)await settle();};
await more();assert.equal(n(),0);box.location.hash="#analysis/technical";listeners.hashchange();await more();assert.equal(n(),15);
timers[60000]();await more();assert.equal(n(),15);now+=36e5;timers[60000]();await more();assert(n()>=20&&n()<=25);assert.equal(st(),0);
const k=n();box.location.hash="#news/stocks";listeners.hashchange();await more();assert.equal(st(),10);assert(asked.some(q=>q.req?.coin==="io:ANTH"));
box.location.hash="#overview";listeners.hashchange();await more();assert.equal(st(),10);""")


def test_a_missing_company_is_asked_again_after_a_minute():
    run(r"""answer=good;live=[{t:now-36e5,o:"1",h:"1",l:"1",c:"1",v:"1"}];
const old=box.fetch;box.fetch=async(u,o)=>{if(!u.includes("hyperliquid"))return old(u,o);const q=JSON.parse(o.body).req;asked.push({req:q});if(!q)throw new Error("offline");const bad=q.coin==="xyz:NVDA"&&busy;
 const s={"4h":144e5}[q.interval]||6e4,x=[];for(let t=Math.ceil(q.startTime/s)*s;t<q.endTime;t+=s)x.push({t,c:String(100)});return{ok:true,json:async()=>bad?[]:x};};
let busy=true;box.location.hash="#news/stocks";START
const more=async()=>{for(let i=0;i<12;i++)await settle();},n=()=>asked.filter(q=>q.req?.coin==="xyz:NVDA").length;
await more();assert.equal(n(),1);assert(app().includes("No price now: Nvidia")&&app().includes("8 stocks"));
busy=false;now+=6e4;timers[60000]();await more();assert.equal(n(),2);assert(app().includes("9 stocks")&&!app().includes("No price now"));
now+=6e4;timers[60000]();await more();assert.equal(n(),2);now+=3e5;timers[60000]();await more();assert.equal(n(),3);""")
