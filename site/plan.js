// The "Buy plan" tab, its money leak check and the alert settings (owner request, 31 Dec 2026). Rules: rules.js. It uses the helpers of index.html.
// Nothing here buys or sells, and nothing changes a forecast. Amounts of the portfolio stay on this device.
"use strict";
const PLAN_KEY="cpx_plan_v1",PLAN_NAMES={week:"Weekly buy: limit price, buy now, missed buy",zone:"Bitcoin changes zone",level:"A level is crossed (daily close)",trend:"50-day average crossed (daily close)",big:"Big move in 1 hour, up or down",bottom:"Bottom signal is strong",coins:"Limit orders of other coins",quiet:"Quiet at night (23:00 to 07:00)"};
const planSaved=()=>{try{return JSON.parse(localStorage.getItem(PLAN_KEY)||"{}");}catch(e){return{};}};
const planState=ui=>ui.plan??={...(globalThis.localStorage?planSaved():{})};
const planSet=ui=>CPX.settings({...planState(ui).settings,tz:Intl.DateTimeFormat().resolvedOptions().timeZone});
const planLine=(a,b,c="")=>'<div class="pn"><span>'+a+'</span><b class="'+c+'">'+b+'</b></div>';
function planMarket(ui,now){
 const m=ui.plan?.market;if(!m||now-m.at>LATE_MS)return null;
 const days=m.prices.BTC,last=ui.px?.live?.BTC?.[0]??m.price,s=CPX.stats(days,last,now);if(!s)return null;
 return{s,change24:CPX.change24(m.bars,last,now),days,at:m.at,bars:m.bars};
}
function planAdvice(d,ui,now,m){
 const ok=d&&now-utcMs(d.generated_at)<=2*CPX.HOUR,muse=ui.muse?.events?.rows??d?.muse?.events?.rows;
 return CPX.advice({s:m.s,now,done:planState(ui).done,bad:ok&&CPX.badNews(d.news?.rows),event:ok?CPX.bigEvent(d.news?.rows,muse,now):null,change24:m.change24,deadline:planSet(ui).deadline});
}
function planWeek(d,ui,now,m){
 const usd=CPX.money;
 const a=planAdvice(d,ui,now,m),set=planSet(ui),s=m.s,head={buy:"Buy $"+set.budget+" now",wait:"Wait",done:"Done for this week"}[a.act];
 return{a,
  top:'<div class="ex" style="margin-top:10px"><b class="'+(a.act==="buy"?"u":"")+'" style="font-size:'+(a.act==="buy"?20:16)+'px">'+head+'.</b> '+esc(a.why)+(a.act==="done"?' <button style="color:var(--cyan);font-weight:700;padding:4px 0" data-plandone="0">I did not buy yet</button>':"")+'</div>',
  bottom:'<p class="s" style="margin:12px 0 0">'+(set.deadline==="none"?"No deadline: buy only on a dip or bad news.":"Sunday 18:00 UTC: buy if not bought yet.")+' 50-day average '+usd(s.ma50)+', <b class="'+(s.price<s.ma50?"d":"u")+'">trend '+(s.price<s.ma50?"down":"up")+'</b>.</p>',
  // Without an order there is no position to mark: a buy at the market price is marked here.
  button:a.act==="done"?"":'<button class="card" style="width:100%;text-align:center;margin:9px 0 0" data-plandone="1">Done, I bought without an order</button>'};
}
// The limit orders that are open on the exchange, typed in by hand, and what to do with each now. Bitcoin also keeps the weekly buy.
// The orders of one coin, highest price first. Before 1 Jan 2027 there was one: p.order (Bitcoin) or p.orders[coin].
const planOrdersOf=(p,c)=>{const v=p.orders?.[c];return(Array.isArray(v)?v:[c==="BTC"?p.order:v].filter(Boolean)).map(o=>o.id?o:{...o,id:o.at}).sort((a,b)=>b.price-a.price);};
const planPicked=p=>p.pick&&CPX.DIPS[p.pick]?p.pick:"BTC";
// Past prices, no deadline, against buying the same amount every Monday (docs/alerts.md).
const PLAN_PAST={ETH:"0.8% less than",LINK:"about the same as (0.3% more than)",HYPE:"1.5% less than (only two years of prices)",SOL:"3.2% less than"};
// Prices of one coin. The other coins have their own 5-minute candles, read when their tab is open or they have an order.
function planCoinMarket(ui,coin,now,m){
 if(coin==="BTC")return{s:m.s,days:m.days,bars:m.bars};
 const own=ui.plan?.coinBars?.[coin],days=ui.plan?.market?.prices?.[coin];if(!days||!own||now-own.at>LATE_MS||!own.bars.length)return null;
 const s=CPX.stats(days,Number(own.bars.at(-1).c),now,CPX.DIPS[coin]);return s&&{s,days,bars:own.bars};
}
// Your average price of a coin, the same as on the DCA page (allApps of index.html): all your files, with sales, moves and rewards,
// in the currency chosen there. after(amount $, price $) is the average once one more order fills. null: no such coin in the files.
function planDca(ui,coin,now){
 const files=typeof allApps==="function"?pfFiles(ui):[];if(!files.length)return null;
 let h=allApps(files,second(now))[coin],rate=1,g="$";
 if(ui.cur==="EUR"&&!files.some(oldFile))try{const r=rateOf(ui.px.fx,dayOf(now),"EUR");h=allApps(inEuros(files,ui.px.fx),second(now))[coin];rate=r;g="€";}catch(e){/* dollars, as on the DCA page */}
 if(!(h?.q>0))return null;
 const show=(v,cents)=>g+v.toLocaleString("en-US",{minimumFractionDigits:cents?2:0,maximumFractionDigits:cents?2:0});
 return{avg:h.cost/h.q,after:(amount,price)=>afterBuy(h.q,h.cost,price/rate,amount/rate),m:v=>show(v,v<100),
  change:v=>Math.abs(v)<.005?"no change":(v>0?"+":"−")+show(Math.abs(v),Math.abs(v)<100)};
}
const planRound=v=>v>=1000?Math.round(v):+v.toFixed(v>=1?2:4);
function planOrder(d,ui,now,m){
 const p=planState(ui),coin=planPicked(p),list=planOrdersOf(p,coin),draft=p.drafts?.[coin],set=planSet(ui),usd=CPX.money,btc=coin==="BTC";
 const week=planWeek(d,ui,now,m),z=CPX.zone(m.s);
 const head='<div class="k"><strong>My buy plan</strong> <span class="pz '+(z==="high"?"w":z==="normal"?"":"u")+'">BTC: '+CPX.ZONE[z]+'</span></div><div class="tabs" style="margin-top:8px">'+Object.keys(CPX.DIPS).map(c=>{const n=planOrdersOf(p,c).length;return'<button data-planpick="coin:'+c+'" class="'+(c===coin?"on":"")+'">'+c+(n>1?" "+n:n?" •":"")+'</button>';}).join("")+'</div>';
 const cm=planCoinMarket(ui,coin,now,m);
 if(!cm)return card(head+'<p class="s" style="margin:8px 0 0">Reading the prices of '+CPX.NAMES[coin]+'…</p>');
 const s=cm.s,dip=+(CPX.DIPS[coin]*100).toFixed(1),adv=btc?planAdvice(d,ui,now,m):{act:"wait",code:"normal"};
 const rule=btc?'<div class="pn"><span>Deadline</span></div><div class="tabs">'+[["sunday","Sunday"],["none","No deadline"]].map(([v,n])=>'<button data-planpick="deadline:'+v+'" class="'+(set.deadline===v?"on":"")+'">'+n+'</button>').join("")+'</div>'+
  '<p class="s" style="margin:0">'+(set.deadline==="none"?"You buy only on a dip or on bad news. In past prices since 2021, with the unused money added to the next buy, this got 1.4% less Bitcoin than buying on Friday.":"Your order stays open over the weekend. In past prices since 2021, this got about the same Bitcoin as buying on Friday (0.1% less).")+'</p>'
  :'<p class="s" style="margin:9px 0 0">No forced buy: the order waits. The dip line of '+CPX.NAMES[coin]+' is '+dip+'% under Monday\'s price. In past prices, waiting for it got '+PLAN_PAST[coin]+' buying every Monday.</p>';
 const field=(name,label,v)=>'<label class="pn"><span>'+label+'</span><input data-planorder="'+name+'" inputmode="decimal" autocomplete="off" value="'+esc(v??"")+'" style="width:45%;background:var(--in);color:#fff;border:1px solid var(--line);border-radius:9px;padding:8px;text-align:right;font:inherit"></label>';
 const form=(id,label,price,amount)=>field("price","Limit price ($)",price)+field("amount","Amount ($)",amount)+'<button class="up2" data-planordersave="'+id+'">'+label+'</button>'+(p.orderError?'<p class="ex" style="margin-top:9px">Type a price and an amount above zero.</p>':"");
 if(!list.length)return card(head+'<p class="s" style="margin:8px 0">Type the order you placed. The app cannot see Revolut X: you change the order there yourself.</p>'+(btc?week.top:"")+planLine("Price now",usd(s.price))+planLine("Dip line, "+dip+"% under Monday",usd(s.line))+planNext(ui,cm.days,s.price,now)+form("new","Save my order",draft?.price,draft?.amount??set.budget)+(btc?week.bottom+week.button:"")+rule);
 const editing=p.edit?.coin===coin?p.edit.id:null,line="the dip line, "+dip+"% under Monday's price.";
 // The highest order follows the dip line and the weekly routine. A lower one only waits for its price.
 const steps=list.map((o,i)=>{
  const entry=p.entries?.[coin+":"+o.at],x=CPX.orderStep({order:o,s,adv,low:CPX.lowSince({bars:[...(entry||[]),...(cm.bars||[])],days:cm.days,price:s.price,from:o.at,now})});
  return{o,i,x,act:i&&x.act!=="check"?"wait":x.act};
 });
 const digits=btc?7:5,reach=price=>{const drop=price/s.weekOpen-1,w=drop<0?CPX.fallWeeks(cm.days,drop,now):null;return w&&w.all?w:null;};
 const share=price=>{const w=reach(price);return w?Math.round(w.hit/w.all*100)+"%":"—";};
 const dca=planDca(ui,coin,now);
 const cols=(a,b,c)=>'<div class="pt ln c3"><span>'+a+'</span><b style="color:#fff">'+b+'</b>'+(c===undefined?"":'<b style="color:#fff">'+c+'</b>')+'</div>';
 // What the fill of this order does to your average: kept, and moved to "target".
 const impact=(o,target)=>{
  const both=target!==undefined,keep=dca&&dca.after(o.amount,o.price),move=dca&&both&&dca.after(o.amount,target),last=move||keep;
  return(dca?'<div class="pn" style="margin-top:8px"><span>Your '+coin+' average (DCA) now</span><b style="font-size:20px">'+dca.m(dca.avg)+'</b></div>':"")+
   (both?'<div class="pt c3"><span></span><span>Keep</span><span>Move</span></div>'+cols("Limit",usd(o.price),usd(target))+cols("Weeks reached",share(o.price),share(target)):dca?'<div class="pt c3"><span></span><span>If it fills</span></div>':"")+
   (dca?cols("Average after",dca.m(keep),both?dca.m(move):undefined)+cols("Change",dca.change(keep-dca.avg),both?dca.change(move-dca.avg):undefined)
    :'<button class="ts" data-go="settings" style="margin:10px 0 0"><span>Add your files to see the effect on your '+coin+' average.</span><u>Add</u></button>')+
   (last&&last>s.price?'<p class="s" style="margin:6px 0 0">Your average stays above the price now.</p>':"");
 };
 const done=(o,cls)=>'<button class="'+cls+'" '+(cls==="up2"?"":'style="width:100%;text-align:center;margin-top:9px" ')+'data-planorderdone="1" data-id="'+o.id+'">Filled, I bought</button>';
 const action=({o,i,x,act})=>{
  if(act==="wait"||act==="keep")return"";
  const move=act==="up"||act==="down",target=move?planRound(x.target):0;
  const[title,why]={up:["Move up to "+usd(x.target),usd(o.price)+" is under the dip line."],down:["Move down to "+usd(x.target),usd(o.price)+" is above the dip line."],
   now:["Cancel it and buy now",adv.why],check:["Check Revolut X","The price reached "+usd(o.price)+". Filled? Tap below."],extra:["Cancel it or keep it as extra","You already bought this week."]}[act];
  return'<div class="card '+(act==="check"||act==="now"?"up":"warn")+'" style="margin:10px 0 0"><div class="pb1" style="font-size:24px;margin:0">'+title+'</div><div class="p">'+esc(why)+'</div>'+
   (move?impact(o,target)+'<button class="up2" data-planordermove="'+o.id+'" data-price="'+target+'">I moved it</button>'
    :act==="extra"?"":impact(act==="now"?{...o,price:s.price}:o)+done(o,"up2"))+
   (!i&&x.far?'<p class="s" style="margin:8px 0 0">Far under the dip line. Keeping it for a crash? Then treat it as a separate order.</p>':"")+'</div>';
 };
 const TAG={wait:["Wait","n"],keep:["Keep","g"],up:["Move","a"],down:["Move","a"],now:["Buy now","g"],check:["Check","g"],extra:["Extra","n"]};
 // One short row for each order, highest first. A lower order fills only after the higher ones, so its average counts them too.
 const GRID="width:100%;display:grid;grid-template-columns:1.25fr .6fr 1fr 14px;gap:8px;align-items:center";
 const filled=n=>{const l=list.slice(0,n),amount=l.reduce((a,o)=>a+o.amount,0);return{amount,price:amount/l.reduce((a,o)=>a+o.amount/o.price,0)};};
 const after=n=>{const f=filled(n);return dca.after(f.amount,f.price);};
 const row=({o,i,x,act})=>{
  const open=editing===o.id,w=reach(o.price),[tag,tone]=TAG[act],v=dca&&after(i+1),soon=act==="check"?null:CPX.chance48(cm.days,s.price,o.price,now);
  return'<div style="border-top:1px solid var(--line);padding:9px 0"><button style="'+GRID+'" data-planorderedit="'+(open?"":o.id)+'" aria-expanded="'+open+'">'+
   '<span><b style="font-size:17px">'+usd(o.price)+'</b> '+(act==="wait"||act==="keep"?"":'<i class="pill '+tone+'" style="font-style:normal">'+tag+'</i>')+'<small class="s" style="display:block">'+pct((o.price/s.price-1)*100)+(soon===null?"":" · "+planOdds(soon)+" reach it in 48 h")+(w?" · "+share(o.price)+" of weeks":"")+'</small></span>'+
   '<span>'+usd(o.amount)+'</span>'+
   '<span style="text-align:right">'+(dca?'<b style="font-size:17px">'+dca.m(v)+'</b><small class="'+(v<dca.avg?"u":"w")+'" style="display:block">'+dca.change(v-dca.avg)+'</small>':'<span class="s">—</span>')+'</span><span class="s">'+(open?"⌃":"⋯")+'</span></button>'+
   (act==="check"||act==="now"?"":'<div style="text-align:right;margin-top:6px"><button class="pill n" style="border:1px solid #2b4169;padding:6px 13px;font-size:12.5px" data-planorderdone="1" data-id="'+o.id+'">Filled, I bought</button></div>')+
   (x.close?'<p class="ex" style="margin:8px 0 0"><b class="w">Getting close:</b> the price is '+((s.price/o.price-1)*100).toFixed(1)+'% above your limit. Review it now.</p>':"")+
   (open?planLine("You get",(o.amount/o.price).toFixed(digits)+" "+coin)+(w?planLine("Weeks with a fall this deep",w.hit+" of "+w.all+" past weeks"):"")+
    (act==="wait"?'<p class="s" style="margin:4px 0">A lower order. Only your highest order follows the dip line.</p>':"")+
    form(o.id,"Save the change",draft?.price??o.price,draft?.amount??o.amount)+'<button class="card del" style="margin-top:8px" data-planorderdone="0" data-id="'+o.id+'">Remove the order</button>':"")+'</div>';
 };
 // The first thing to read: your average now, and where your open orders take it.
 const all=filled(list.length),end=dca&&after(list.length);
 const hero=dca?'<div style="margin-top:12px"><div class="s">Your '+coin+' average (DCA), if '+(list.length>1?"all "+list.length+" orders fill":"your order fills")+'</div>'+
   '<div style="display:flex;align-items:baseline;gap:9px;flex-wrap:wrap"><span class="s" style="font-size:19px">'+dca.m(dca.avg)+' →</span><b style="font-size:34px;line-height:1.2">'+dca.m(end)+'</b></div>'+
   '<b class="'+(end<dca.avg?"u":"w")+'">'+dca.change(end-dca.avg)+' per '+coin+'</b> <span class="s">for '+usd(all.amount)+'</span></div>'
  :'<button class="ts" data-go="settings" style="margin:12px 0 0"><span>Add your files to see what your orders do to your '+coin+' average.</span><u>Add</u></button>';
 const actions=steps.map(action).join("");
 const prices='<div class="pn" style="margin-top:10px"><span>'+coin+' <b style="color:#fff">'+usd(s.price)+'</b></span><span>Dip line (−'+dip+'%) <b style="color:#fff">'+usd(s.line)+'</b></span></div>';
 // The weekly Bitcoin buy is not lost on another coin's tab.
 const other=!btc&&week.a.act==="buy"?'<div class="ex" style="margin-top:10px"><b class="u">Bitcoin: buy $'+set.budget+' now.</b> Open the BTC tab.</div>':"";
 const add=list.length>=CPX.MAX_ORDERS?'<p class="s" style="margin:9px 0 0">'+CPX.MAX_ORDERS+' orders for one coin is the most.</p>'
  :editing==="new"?'<div class="pn"><span><strong>New order</strong></span></div>'+form("new","Save my order",draft?.price,draft?.amount??set.budget)+'<button class="card" style="width:100%;text-align:center;margin-top:8px" data-planorderedit="">Close</button>'
  :'<button class="card" style="width:100%;text-align:center;margin-top:8px" data-planorderedit="new">+ Add another order</button>';
 // The rule is read once: it stays closed until tapped.
 const more=btc?'<details class="info" data-grp="planrule"'+(ui.open?.includes("planrule")?" open":"")+'><summary><i aria-hidden="true">ⓘ</i> Deadline: '+(set.deadline==="none"?"none":"Sunday")+'</summary>'+rule+'</details>':rule;
 return card(head+hero+(btc?week.top:other)+prices+planNext(ui,cm.days,s.price,now,steps.find(x=>x.act!=="check")?.o)+actions+
  '<div class="s" style="'+GRID+';margin:10px 0 5px"><span>Buy at</span><span>Amount</span><span style="text-align:right">Average after</span><span></span></div>'+steps.map(row).join("")+add+(btc?week.bottom:"")+more+
  '<p class="s" style="margin:6px 0 0">'+(btc?"The news layer is a test and is not proven. ":"")+'Information only, not advice.</p>');
}
// The chance that a day closes at or below each level within 3 months and 1 year. Same method as Monte Carlo: moves of the last
// 365 closed days in blocks of 5, average taken out. It takes no direction. null: too few closed days without a gap.
const PLAN_AHEAD=[90,365],PLAN_PATHS=10000,planLows=new WeakMap();
function planChances(days,price,levels,now){
 const today=CPX.dayKey(now);let c=planLows.get(days);
 if(c?.today!==today){
  const list=[];
  for(const k of Object.keys(days).filter(k=>k<today).sort()){const n=Date.parse(k)/CPX.DAY,v=days[k].c;if(!(v>0)||list.length&&n!==list.at(-1)[0]+1)list.length=0;if(v>0)list.push([n,v]);}
  c={today,lows:null};
  if(list.length>MC_WINDOW&&list.at(-1)[0]===Date.parse(today)/CPX.DAY-1){
   const ahead=PLAN_AHEAD.at(-1),sum=mcPaths(list,list.length-1,"BTC",PLAN_PATHS,ahead);
   c.lows=PLAN_AHEAD.map(()=>new Float64Array(PLAN_PATHS));
   for(let p=0;p<PLAN_PATHS;p++){let low=0;for(let n=0;n<ahead;n++){low=Math.min(low,sum[p*ahead+n]);const h=PLAN_AHEAD.indexOf(n+1);if(h>=0)c.lows[h][p]=low;}}
  }
  planLows.set(days,c);
 }
 return c.lows&&levels.map(l=>{const at=Math.log(l/price);return c.lows.map(v=>v.reduce((a,x)=>a+(x<=at),0)/v.length);});
}
const planOdds=p=>CPX.chanceText(p);
// The next two days of one coin: the chance that the price reaches the nearest order, and the likely low and high. Past moves, not a
// forecast. Prices are Hyperliquid's: it says nothing about whether the order fills on Revolut X.
function planNext(ui,days,price,now,order){
 const r=CPX.range24(days,price,now);if(!r)return"";
 const usd=CPX.money,p=order?CPX.chance48(days,price,order.price,now):null;
 return'<div class="ex" style="margin:10px 0 0">'+
  (p===null?"":'<div class="pn"><span>Price reaches '+usd(order.price)+' in 48 hours</span><b style="font-size:24px">'+planOdds(p)+'</b></div>')+
  '<div class="pn"><span>Next 24 hours, low to high</span><b style="font-size:17px">'+usd(r.low)+' – '+usd(r.high)+'</b></div>'+
  '<details class="info" data-grp="plannext"'+(ui.open?.includes("plannext")?" open":"")+'><summary><i aria-hidden="true">ⓘ</i> How this is worked out</summary><p class="s">From past days, sized to how much the price moved lately (recent days count most). 9 of 10 times the price did not go under the low, and 9 of 10 times not over the high. Tested on 2021 to 2023: Bitcoin falls of 1% to 10% came about as often as said. It does not know about news and takes no direction. Prices are Hyperliquid prices. Revolut X has its own price and order book, so a price reached here does not mean that your order fills there.</p></details></div>';
}
function planLevels(m,now){
 const s=m.s,levels=CPX.levels(s);
 // Prices read before midnight UTC hold an unfinished last day: no chance until they are read again.
 const odds=CPX.dayKey(m.at)===CPX.dayKey(now)?planChances(m.days,s.price,levels.map(l=>l.price),now):null;
 return card('<div class="k"><strong>How far could it fall?</strong></div><div class="pt c3"><span>Level</span><span>From now</span><span>$100 becomes</span></div>'+levels.map((l,i)=>{const c=l.price/s.price-1;
  return'<div class="pt ln c3"><span>'+usd(l.price)+'<small class="s" style="display:block">'+l.name+'</small></span><b class="'+(c<0?"d":"u")+'">'+(c<0?pct(c*100):"passed")+'</b><b>'+(c<0?usd(100*(1+c)):"—")+'</b></div>'+(c<0&&odds?'<p class="s" style="margin:0 0 6px">Chance of a daily close that low: <b>'+planOdds(odds[i][0])+'</b> within 3 months, <b>'+planOdds(odds[i][1])+'</b> within 1 year</p>':"");}).join("")+
  '<p class="s" style="margin:9px 0 0">Past patterns, not a forecast. Top since 2020: '+usd(s.top)+'.</p>'+(odds?'<p class="s" style="margin:6px 0 0">Chances: 10,000 simulated paths from the daily moves of the last 365 days, with no direction up or down. Not tested on the past for such long times. A crash larger than anything in the last year can be more likely than shown.</p>':""));
}
function planCoins(ui,now){
 const m=ui.plan.market;
 return card('<div class="k"><strong>Other coins</strong> <span class="s">price only, no extra buying</span></div>'+COINS.filter(c=>c!=="BTC").map(c=>{const days=m.prices[c],last=days&&days[Object.keys(days).sort().at(-1)]?.c,s=days&&CPX.stats(days,last,now);
  return planLine(COIN[c][0],s?Math.round((1-s.price/s.top)*100)+"% below its top":"too little history");}).join(""));
}
// The real price of the last day, the newest range, and dotted: the forecast of the start of the day, which stays as it was.
// Dashed amber: your open Bitcoin buy limits. The highest one is always on the graph; a lower one only when it is inside the drawn prices.
function planGraph(d,now,orders=[]){
 const f=d?.page?.forecasts?.latest,old=d?.page?.forecasts?.today,has=p=>p&&good(p.models?.chronos?.["24h"]);
 if(!has(f)||!fresh(f.origin_utc,now))return"";
 const lines=p=>[0,4,8].map(i=>rangeLine(p,"24h","chronos",i)),L=lines(f),ghost=has(old)&&old.origin_utc!==f.origin_utc?lines(old):[],act=(d.page.prices||[]).filter(([t])=>t<=now);
 const all=[...act,...L.flat(),...ghost.flat()],t0=Math.min(...all.map(x=>x[0])),t1=Math.max(...all.map(x=>x[0])),prices=[...all.map(x=>x[1]),...orders.slice(0,1).map(o=>o.price)],lo=Math.min(...prices),hi=Math.max(...prices),mine=orders.map(o=>o.price).filter(v=>v>=lo&&v<=hi);
 // Each label is above its line, and left out when it would touch the last label shown.
 let shown=-99;
 const limit=v=>{const y=Y(v),at=y-4,text=at-shown>=13;if(text)shown=at;return'<line x1="6" y1="'+y.toFixed(1)+'" x2="312" y2="'+y.toFixed(1)+'" stroke="#ffc05c" stroke-width="1.5" stroke-dasharray="7 4"/>'+(text?'<text x="6" y="'+at.toFixed(1)+'" style="fill:#ffc05c;font-size:11px;font-weight:700">Limit '+usd(v)+'</text>':"");};
 const X=t=>6+(t-t0)/(t1-t0)*306,Y=v=>10+(hi-v)/(hi-lo||1)*180,P=a=>a.map(([t,v])=>X(t).toFixed(1)+","+Y(v).toFixed(1)).join(" "),path=(a,c,w,dash="")=>'<polyline points="'+P(a)+'" fill="none" stroke="'+c+'" stroke-width="'+w+'"'+(dash?' stroke-dasharray="'+dash+'"':"")+'/>';
 const tag=(v,c)=>'<text x="368" y="'+(Y(v)+4).toFixed(1)+'" text-anchor="end" style="fill:'+c+';font-size:11px;font-weight:700">'+usd(v)+'</text>';
 return card('<div class="k"><strong>Range of the next 24 hours</strong></div><div class="s" style="margin:3px 0 6px">Forecast made '+dayWord(utcMs(f.origin_utc),now)+" at "+clock(utcMs(f.origin_utc))+'</div><svg viewBox="'+(mine.length?"0 -8 372 222":"0 0 372 214")+'" width="100%" role="img" aria-label="Bitcoin price and forecast range"><polygon points="'+P(L[2])+" "+P([...L[0]].reverse())+'" fill="#8f7bff" opacity=".25"/>'+
  path(L[0],"#b9a5ff",1.3)+path(L[2],"#b9a5ff",1.3)+path(L[1],"#fff",2,"6 4")+ghost.map(a=>path(a,"#8190b0",1.3,"2 4")).join("")+mine.map(limit).join("")+path(act,"#22d9f5",2.4)+tag(L[2].at(-1)[1],"#b9a5ff")+tag(L[1].at(-1)[1],"#fff")+tag(L[0].at(-1)[1],"#b9a5ff")+
  '<text x="6" y="210" class="ax">'+esc(cap(dayWord(t0,now)))+" "+clock(t0)+'</text><text x="312" y="210" text-anchor="end" class="ax">'+esc(dayWord(t1,now))+" "+clock(t1)+'</text></svg><div class="lg"><span><i style="background:#22d9f5"></i>Real price</span><span><i style="background:#8f7bff"></i>Newest range</span><span><i style="background:#fff"></i>Middle of the range</span>'+(ghost.length?'<span><i style="background:#8190b0"></i>Forecast of the start of the day</span>':"")+(mine.length?'<span><i style="background:#ffc05c"></i>Your buy limit</span>':"")+'</div><p class="s" style="margin:6px 0 0">White dashed line: the middle price of Model 1. The model gives the same chance to end above it or below it. It is not a target.</p>');
}
// Weeks of the news trial with both buys: how much more (or less) Bitcoin the routine got with the news rule than without it.
function planTrial(ui){
 const rows=Object.values(ui.plan?.server?.trial||{}).filter(x=>x&&x.monday>0&&x.price>0&&x.base>0),coins=k=>rows.reduce((a,x)=>a+1/x[k],0);
 const line=(name,a,b)=>{const g=(coins(a)/coins(b)-1)*100;return planLine(name,pct(g),g>0?"u":g<0?"d":"");};
 return card('<div class="k"><strong>News trial</strong> '+TEST+'</div>'+(!rows.length?'<p class="s" style="margin:8px 0 0">No week yet. It starts when the alerts are set up.</p>':planLine("Weeks",rows.length+" of 26")+planLine("Weeks where the news changed the buy",rows.filter(x=>x.price!==x.base).length)+line("Coins with the news rule, against without it","price","base")+line("Coins of the routine, against buying each Monday","price","monday"))+'<p class="s" style="margin:9px 0 0">After 26 weeks: keep the news rule only if it got more coins than the routine without it.</p>');
}
// Your own buys: purchases only (no moves, no rewards), from the files on this device.
function planBuys(ui){return Object.entries(ui.pf||{}).flatMap(([k,f])=>(f?.rows||[]).filter(r=>HELD.includes(r[1])&&r[2]>0&&r[3]>0&&!r[4]).map(r=>({app:k,at:utcMs(r[0]+"Z"),coin:r[1],qty:r[2],paid:r[3]}))).filter(x=>Number.isFinite(x.at));}
// What was paid above the market price of the same 4 hours: fees and price gap. An estimate: the exact price of the minute is not known.
function planCost(buys,bars){
 const out={};
 for(const b of buys){const bar=bars?.[b.coin]?.find(x=>b.at>=x[0]&&b.at<x[0]+4*CPX.HOUR);if(!bar)continue;const o=out[b.app]??={n:0,paid:0,market:0};o.n++;o.paid+=b.paid;o.market+=b.qty*bar[1];}
 return out;
}
function planLeak(ui,now){
 const buys=planBuys(ui);if(!buys.length)return card('<div class="k"><strong>Money leak check</strong></div><p class="p">Add your Revolut and Neverless files to see what your buys cost.</p><button class="ts" data-go="settings"><span>Your files stay on this device.</span><u>Settings</u></button>');
 const cost=planCost(buys,ui.plan?.bars),H=Object.fromEntries(Object.keys(PF_NAME).map(k=>[k,holdings(ui.pf?.[k],second(now))])),m=ui.plan?.market;
 const value=k=>HELD.reduce((a,c)=>{const q=H[k][c]?.q||0,days=m?.prices[c],p=days?.[Object.keys(days).sort().at(-1)]?.c;return a+(q>0&&p?q*p:0);},0),total=Object.keys(PF_NAME).reduce((a,k)=>a+value(k),0),never=value("neverless"),on=planState(ui).interest!==false;
 return card('<div class="k"><strong>Money leak check</strong></div>'+
  (Object.keys(cost).length?Object.entries(cost).map(([k,o])=>{const p=(o.paid/o.market-1)*100;return planLine(PF_NAME[k]+", "+o.n+" buys",Math.abs(p)<.05?"at the market price":Math.abs(p).toFixed(1)+"% "+(p>0?"above":"below")+" market ("+usd(Math.abs(o.paid-o.market),2)+")",p>.5?"d":"");}).join(""):'<p class="s" style="margin:8px 0 0">Reading past prices…</p>')+
  (total>0&&never>0?planLine("Value held in Neverless",Math.round(never/total*100)+"% of your coins",on?"w":"")+'<div class="ex" style="margin:8px 0">'+(on?"Interest on: these coins are placed with other companies. There is no insurance, and you could lose them.":"Interest off. Ask Neverless to confirm that your coins are not placed with others.")+'</div><button class="ts" data-planinterest="'+(on?"0":"1")+'"><span>Neverless interest is '+(on?"on":"off")+'</span><u>Change</u></button>':"")+
  '<p class="s" style="margin:9px 0 0">The cost is an estimate from the average price of the 4 hours of each buy. Small differences are normal.</p>');
}
// Your average price, and the price of buying the same amount every week since your first buy.
function planScore(ui,m,now){
 const buys=planBuys(ui).filter(b=>b.coin==="BTC").sort((a,b)=>a.at-b.at);if(!buys.length||!m)return"";
 const paid=buys.reduce((a,b)=>a+b.paid,0),qty=buys.reduce((a,b)=>a+b.qty,0),weekly=[];
 for(let t=buys[0].at;t<now;t+=7*CPX.DAY){const x=m.days[CPX.dayKey(t)];if(x)weekly.push(x.c);}
 if(!weekly.length)return"";
 const flat=weekly.length/weekly.reduce((a,p)=>a+1/p,0),avg=paid/qty;
 return card('<div class="k"><strong>Your Bitcoin buys</strong></div>'+planLine("Bought",qty.toFixed(5)+" BTC")+planLine("Your average price",usd(avg))+planLine("Same money every week since your first buy",usd(flat))+planLine("Value now against money paid",pct((qty*m.s.price/paid-1)*100),qty*m.s.price>=paid?"u":"d"));
}
function planPage(d,ui,now){
 const m=planMarket(ui,now),move=typeof moveCard==="function"&&d?moveCard(d,d.page?.prices||[],ui,now):"";
 if(!m)return card('<div class="k"><strong>Buy plan</strong></div><p class="p">'+(ui.plan?.failed?"The prices cannot be read now. The app tries again by itself.":"Reading the prices…")+'</p>')+planGraph(d,now)+planLeak(ui,now)+'<div class="note">This app is information only. It is not financial advice.</div>';
 return planOrder(d,ui,now,m)+move+planGraph(d,now,planOrdersOf(planState(ui),"BTC"))+planLevels(m,now)+planScore(ui,m,now)+planLeak(ui,now)+planTrial(ui)+planCoins(ui,now);
}
function planSettings(ui){
 const set=planSet(ui),s=planState(ui),toggle=k=>'<button class="pn pw" data-plantoggle="'+k+'" aria-pressed="'+set[k]+'"><span>'+PLAN_NAMES[k]+'</span><i class="'+(set[k]?"on":"")+'"></i></button>';
 const choose=(name,key,values,unit)=>'<div class="pn"><span>'+name+'</span></div><div class="tabs">'+values.map(v=>'<button data-planpick="'+key+':'+v+'" class="'+(set[key]===v?"on":"")+'">'+unit(v)+'</button>').join("")+'</div>';
 return card('<h2>Alerts</h2>'+Object.keys(PLAN_NAMES).map(toggle).join("")+choose("Weekly amount","budget",[10,15,20],v=>"$"+v)+choose("Size of a big move","move",[2,3,4,5],v=>v+"%")+
  '<button class="up2" data-planallow="1">'+(s.alerts?"Alerts are on · send my changes again":"Allow alerts on this phone")+'</button>'+(s.alerts?'<button class="card del" data-planallow="0">Stop alerts on this phone</button>':"")+(s.message?'<p class="ex" style="margin-top:9px">'+esc(s.message)+'</p>':""));
}

/* The browser part of the plan */
if(globalThis.document?.addEventListener){
 const save=()=>{const p=planState(ui),{settings,done,interest,alerts,pick}=p,orders=Object.fromEntries(Object.keys(CPX.DIPS).map(c=>[c,planOrdersOf(p,c)]));localStorage.setItem(PLAN_KEY,JSON.stringify({settings,done,interest,alerts,orders,pick}));};
 const open=()=>["plan","settings"].includes(route(location.hash).page);
 let loading=false,again=false;
 const loadPlan=async()=>{
  if(!open())return;if(loading){again=true;return;}loading=true;const now=Date.now(),p=planState(ui);
  try{
   if(!(now-p.market?.at<5*60000&&CPX.dayKey(p.market.at)===CPX.dayKey(now))){
    const prices=await dailyPrices(Date.parse("2020-08-01T00:00:00Z"),now),five=await getJson(HL_URL,{type:"candleSnapshot",req:{coin:"BTC",interval:"5m",startTime:now-CPX.DAY-30*60000,endTime:now}});
    p.market={at:now,prices,bars:five,price:Number(five.at(-1).c)};p.failed=false;draw();
   }
   // For each coin with an order, and the open tab: its candles of the last day, and once the rest of the day of entry.
   for(const coin of Object.keys(CPX.DIPS)){
    const list=planOrdersOf(p,coin);
    if(coin!=="BTC"&&(list.length||p.pick===coin)&&!(now-p.coinBars?.[coin]?.at<5*60000)){
     const bars=await getJson(HL_URL,{type:"candleSnapshot",req:{coin,interval:"5m",startTime:now-CPX.DAY-30*60000,endTime:now}}).catch(()=>null);
     if(bars?.length){(p.coinBars??={})[coin]={at:now,bars};draw();}
    }
    for(const o of list){
     const day=CPX.entryDay(o.at,now),key=coin+":"+o.at;if(!day||p.entries?.[key])continue;
     const bars=await getJson(HL_URL,{type:"candleSnapshot",req:{coin,...day}}).catch(()=>null);
     if(bars){(p.entries??={})[key]=bars;draw();}
    }
   }
   // Past prices of 4 hours for the money leak check: only the name of the coin and the dates are sent.
   const buys=planBuys(ui),coins=[...new Set(buys.map(b=>b.coin))];
   if(coins.length&&!(now-p.barsAt<CPX.HOUR)){
    const from=Math.max(Math.min(...buys.map(b=>b.at))-4*CPX.HOUR,now-800*CPX.DAY),all=await Promise.all(coins.map(coin=>getJson(HL_URL,{type:"candleSnapshot",req:{coin,interval:"4h",startTime:from,endTime:now}})));
    p.bars=Object.fromEntries(coins.map((c,i)=>[c,all[i].map(x=>[x.t,(+x.o+ +x.h+ +x.l+ +x.c)/4])]));p.barsAt=now;draw();
   }
   const res=await fetch("private/alerts",{cache:"no-store",redirect:"manual"});p.server=res.ok?await res.json():null;draw();
  }catch(e){p.failed=true;draw();}finally{loading=false;if(again){again=false;loadPlan();}}
 };
 const sendPhone=async remove=>{
  const p=planState(ui);
  try{
   if(!("PushManager" in window))throw new Error("This browser cannot show alerts.");
   const info=await fetch("private/alerts",{cache:"no-store",redirect:"manual"});if(!info.ok)throw new Error(info.status===503?"Alerts are not set up yet (docs/alerts.md).":"Sign in to the app again, then retry.");
   const{publicKey}=await info.json(),reg=await navigator.serviceWorker.register("sw.js");await navigator.serviceWorker.ready;
   if(!remove&&await Notification.requestPermission()!=="granted")throw new Error("Alerts are blocked in the phone settings.");
   let sub=await reg.pushManager.getSubscription();
   if(!sub&&!remove)sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:Uint8Array.from(atob(publicKey.replace(/-/g,"+").replace(/_/g,"/")),c=>c.charCodeAt(0))});
   // The highest order of each coin goes where an older alert program reads it, the others beside it.
   const open=Object.keys(CPX.DIPS).map(c=>[c,planOrdersOf(p,c).map(o=>({price:o.price,at:o.at}))]),first=Object.fromEntries(open.map(([c,l])=>[c,l[0]]));
   const more=Object.fromEntries(open.filter(([,l])=>l.length>1).map(([c,l])=>[c,l.slice(1)]));
   if(sub){const res=await fetch("private/alerts",{method:"POST",redirect:"manual",headers:{"content-type":"application/json"},body:JSON.stringify({subscription:sub.toJSON(),settings:{...planSet(ui),order:first.BTC?.price||0,orderAt:first.BTC?.at||0,orders:Object.fromEntries(CPX.ALTS.filter(c=>first[c]).map(c=>[c,first[c]])),more},done:p.done||"",remove})});if(!res.ok)throw new Error("The settings were not saved. Try again.");}
   if(remove&&sub)await sub.unsubscribe();
   p.alerts=!remove;p.message=remove?"Alerts are off on this phone.":"Saved. Alerts come to this phone.";
  }catch(e){p.message=e.message;}
  save();draw();
 };
 document.addEventListener("click",e=>{
  const b=e.target.closest("button");if(!b)return;if(b.dataset.planordersave||b.dataset.planorderdone!==undefined||b.dataset.planorderedit!==undefined||b.dataset.planordermove||b.dataset.planpick?.startsWith("coin:"))document.activeElement?.blur?.();const s=b.dataset,p=planState(ui);
  if(s.plandone!==undefined){p.done=s.plandone==="1"?CPX.weekId(Date.now()):"";}
  else if(s.plantoggle)p.settings={...planSet(ui),[s.plantoggle]:!planSet(ui)[s.plantoggle]};
  else if(s.planpick?.startsWith("coin:")){p.pick=s.planpick.slice(5);p.orderError=false;p.edit=null;save();draw();loadPlan();return;}
  else if(s.planpick){const[k,v]=s.planpick.split(":");p.settings={...planSet(ui),[k]:k==="deadline"?v:Number(v)};}
  else if(s.planorderedit!==undefined){const coin=planPicked(p);p.edit=s.planorderedit?{coin,id:s.planorderedit==="new"?"new":Number(s.planorderedit)}:null;p.orderError=false;delete p.drafts?.[coin];draw();return;}
  else if(s.planordersave){
   const coin=planPicked(p),list=planOrdersOf(p,coin),o=list.find(x=>String(x.id)===s.planordersave);
   // "46,000" is a thousands comma, "0,95" a decimal one.
   const read=(k,old)=>{const t=p.drafts?.[coin]?.[k];return t===undefined?old:Number(String(t).replace(/[$\s]/g,"").replace(/(?<=^[1-9]\d{0,2}),(?=\d{3}(\D|$))/g,"").replace(",","."));};
   const price=read("price",o?.price),amount=read("amount",o?.amount??planSet(ui).budget);
   p.orderError=!(price>0&&price<1e7&&amount>0&&amount<1e7);
   // A new price starts a new watch: only prices after this moment count as reaching it.
   if(!p.orderError&&(o||list.length<CPX.MAX_ORDERS)){const at=o?.price===price?o.at:Date.now();(p.orders??={})[coin]=[...list.filter(x=>x!==o),{id:o?.id??Date.now(),price,amount,at}];if(coin==="BTC")p.order=undefined;p.edit=null;delete p.drafts?.[coin];}
  }
  else if(s.planordermove){
   const coin=planPicked(p),price=Number(s.price);if(!(price>0))return;
   (p.orders??={})[coin]=planOrdersOf(p,coin).map(x=>String(x.id)===s.planordermove?{...x,price,at:Date.now()}:x);if(coin==="BTC")p.order=undefined;
  }
  else if(s.planorderdone!==undefined){
   // A wrong tap would remove the order, so Filled asks first.
   if(s.planorderdone==="1"&&!window.confirm("Did this order fill? It is removed from the list."))return;
   const coin=planPicked(p),list=planOrdersOf(p,coin);
   (p.orders??={})[coin]=list.filter(x=>String(x.id)!==s.id);p.edit=null;delete p.drafts?.[coin];
   if(coin==="BTC"){p.order=undefined;if(s.planorderdone==="1")p.done=CPX.weekId(Date.now());}
  }
  else if(s.planinterest!==undefined)p.interest=s.planinterest==="1";
  else if(s.planallow!==undefined){sendPhone(s.planallow==="0");return;}
  else return;
  save();draw();if(s.planordersave||s.planordermove)loadPlan();if(p.alerts&&s.planinterest===undefined)sendPhone(false);
 });
 // What is typed is kept at once: the page draws again every few minutes.
 document.addEventListener("input",e=>{const k=e.target.dataset?.planorder;if(!k)return;const p=planState(ui);((p.drafts??={})[planPicked(p)]??={})[k]=e.target.value;});
 window.addEventListener("hashchange",loadPlan);
 setInterval(()=>{if(document.visibilityState==="visible")loadPlan();},60000);
 loadPlan();
}
