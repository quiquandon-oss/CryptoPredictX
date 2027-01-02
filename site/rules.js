// The buying routine and the alerts (owner request, 31 Dec 2026). One copy for the app (site/plan.js) and the alert program (alerts/worker.js).
// $15 (a setting) every week, never more and never skipped. Only the moment changes. Information only: nothing here buys or sells,
// and nothing changes a forecast.
(function(){
"use strict";
const HOUR=3600000,DAY=24*HOUR,DIP=.05,DEADLINE=6,LAST_HOUR=18,NEAR=.005,CLOSE=.02,MAX_ORDERS=5; // 6 = Sunday, counted from Monday = 0; the hour is UTC
const dayKey=t=>new Date(t).toISOString().slice(0,10),weekday=t=>(new Date(t).getUTCDay()+6)%7,weekId=t=>dayKey(t-weekday(t)*DAY);
const num=v=>typeof v==="number"&&Number.isFinite(v)&&v>0;
// Sunday evening: the last hours of the week.
const lastCall=now=>weekday(now)===DEADLINE&&new Date(now).getUTCHours()>=LAST_HOUR;
const mean=a=>a.reduce((x,y)=>x+y,0)/a.length;
// days: {"2026-12-30":{h,l,c}} of one coin, in UTC. price: the price now. The day of today is not part of an average.
// The dip line of each coin: the depth that a week reached about as often as Bitcoin's 5% (46% of the weeks, past prices since 2021;
// HYPE: since late 2024). Only Bitcoin has a weekly amount and a deadline.
const DIPS={BTC:DIP,ETH:.06,LINK:.085,HYPE:.09,SOL:.09},NAMES={BTC:"Bitcoin",ETH:"Ethereum",LINK:"Chainlink",HYPE:"Hyperliquid",SOL:"Solana"},ALTS=["ETH","LINK","HYPE","SOL"];
// A price: no cents from $1,000 up, cents below, four decimals under $1.
const money=v=>"$"+(v>=1000?Math.round(v).toLocaleString("en-US"):v.toLocaleString("en-US",{maximumFractionDigits:v>=1?2:4}));
// Not reached yet, but within 2% above the limit: time to look at it again.
const isClose=(price,low,limit)=>Math.min(price,low??price)>limit&&price<=limit*(1+CLOSE);
function stats(days,price,now,dip=DIP){
 const today=dayKey(now),closed=Object.keys(days).filter(d=>d<today).sort();
 if(!num(price)||closed.length<200)return null;
 const c=closed.map(d=>days[d].c),top=Math.max(price,...Object.keys(days).map(d=>days[d].h)),monday=weekId(now),before=closed.filter(d=>d<monday);
 const topDay=Object.keys(days).sort().reduce((a,d)=>!a||days[d].h>days[a].h?d:a,null),since=closed.filter(d=>d>=topDay).map(d=>days[d].c);
 // A market that never closes: the price at the start of Monday is the last close before it.
 const open=before.length?days[before.at(-1)].c:price,week=Object.keys(days).filter(d=>d>=monday&&d<=today).map(d=>days[d].l);
 return{price,top,ma200:mean(c.slice(-200)),ma50:mean(c.slice(-50)),lowClose:since.length?Math.min(...since):price,weekOpen:open,weekLow:Math.min(price,...week),line:open*(1-dip),lastClose:c.at(-1),prevClose:c.at(-2),
  prev50:mean(c.slice(-51,-1))};
}
// A label for information. It does not change the amount.
const zone=s=>s.price<.3*s.top?"deep":s.price<.5*s.top?"crash":s.price>1.4*s.ma200?"high":"normal";
const ZONE={high:"Too high",normal:"Normal",crash:"Crash",deep:"Deep crash"};
function levels(s){
 const at=(name,price,why)=>({id:why,name,price});
 return[at("Lowest close since the top",s.lowClose,"low"),at("70% below the top",.3*s.top,"d70"),at("74% below: repeat of 2022, mild",.26*s.top,"d74"),
  at("77% below: repeat of 2022",.23*s.top,"d77"),at("84% below: repeat of 2018",.16*s.top,"d84")].sort((a,b)=>b.price-a.price);
}
// The change against the price 24 hours before: the close of the last 5-minute candle that had ended then. 0 (no news or jump rule)
// when the candles do not have that price. bars: Hyperliquid candles {t: start, c: close}, oldest first.
function change24(bars,price,now){
 const then=now-DAY,x=bars.filter(b=>{const end=b.t+300000;return end<=then&&end>then-HOUR/2;}).at(-1);
 return num(price)&&num(Number(x?.c))?(price/Number(x.c)-1)*100:0;
}
// News: at least two of the AIs call today's Bitcoin news strongly bad.
function badNews(rows){return(Array.isArray(rows)?rows:[]).filter(r=>r?.status==="ok"&&r.recap?.totals?.BTC<=-1).length>=2;}
// The next event of the highest importance in the next 24 hours.
function bigEvent(rows,muse,now){
 const all=[...(Array.isArray(rows)?rows:[]).flatMap(r=>r?.status==="ok"&&Array.isArray(r.recap?.events)?r.recap.events:[]),...(Array.isArray(muse)?muse:[])];
 return all.map(e=>({name:String(e?.name||"").slice(0,60),at:Date.parse(e?.time_utc),day:e?.all_day===true,importance:e?.importance})).filter(e=>e.importance>=3&&e.at+(e.day?DAY:0)>now&&e.at-now<=DAY).sort((a,b)=>a.at-b.at)[0]||null;
}
// What to do now. The order matters: the Sunday deadline beats every "wait".
function advice({s,now,done,bad,event,change24,deadline="sunday"}){
 if(done===weekId(now))return{act:"done",code:"done",why:"You bought this week."};
 if(s.weekLow<=s.line)return{act:"buy",code:"dip",why:"The price reached the dip line, 5% under Monday's price."};
 if(bad&&change24<=-3)return{act:"buy",code:"news",why:"Strongly bad news and a fall of 3% or more: you buy the fear."};
 if(deadline!=="none"&&lastCall(now))return{act:"buy",code:"deadline",why:"It is Sunday evening: buy, whatever the price."};
 if(event)return{act:"wait",code:"event",why:"A very important event is less than 24 hours away: "+event.name+"."};
 if(change24>=3)return{act:"wait",code:"jump",why:"The price jumped 3% or more in a day: do not chase it."};
 return{act:"wait",code:"normal",why:deadline==="none"?"Nothing special. There is no deadline: wait for the dip line.":"Nothing special. The dip line or Sunday evening decides."};
}
// The lowest price since a time, so that a short fall between two looks is not lost: the candles that end after it, and the daily
// prices of the later days. bars: {t: start, T: end, l: low}; without T a candle is 5 minutes. The candle that holds the time counts
// too, so a fall just before it can show as reached: better to look once too often. from 0: not known, only the price now.
function lowSince({bars,days,price,from,now}){
 if(!num(from))return price;
 const first=dayKey(from);
 return Math.min(price,...(bars||[]).filter(b=>(b.T??b.t+299999)>=from&&num(Number(b.l))).map(b=>Number(b.l)),...Object.keys(days||{}).filter(d=>d>first&&d<=dayKey(now)).map(d=>days[d].l));
}
// The 24 hours of candles stop reaching the day of entry after one day. The rest of that day is then read on its own:
// the request, or null when it is not needed. Hyperliquid keeps about 17 days of 5-minute candles, much more of 1-hour ones.
function entryDay(from,now){
 if(!num(from)||from>now-DAY)return null;
 return{interval:now-from<16*DAY?"5m":"1h",startTime:from,endTime:Date.parse(dayKey(from))+DAY-1};
}
// What to do with a limit order that is open on the exchange. It only compares prices: it cannot see the exchange.
// order: {price, at: when it was typed in}. low: the lowest price since then (lowSince).
function orderStep({order,s,adv,low}){
 const price=order.price,far=price<s.line*.9,close=isClose(s.price,low,price);
 if(Math.min(s.price,low??s.price)<=price)return{act:"check",target:price,far,close};
 if(adv.act==="done")return{act:"extra",target:price,far,close};
 if(adv.act==="buy")return{act:"now",target:s.price,far,close};
 return{act:Math.abs(price/s.line-1)<=NEAR?"keep":price<s.line?"up":"down",target:s.line,far,close};
}
// In how many of the past full weeks the price fell at least this far (a share, such as -0.2) below Monday's starting price.
function fallWeeks(days,drop,now){
 let hit=0,all=0;
 for(const d of Object.keys(days).sort()){
  const t=Date.parse(d);if(weekday(t)!==0||t+7*DAY>now)continue;
  const open=days[dayKey(t-DAY)]?.c,week=Array.from({length:7},(_,i)=>days[dayKey(t+i*DAY)]);
  if(!open||week.some(x=>!x))continue;
  all++;if(Math.min(...week.map(x=>x.l))/open-1<=drop)hit++;
 }
 return{hit,all};
}
// What came after each past day: how low the next `ahead` days went and how high, measured in the usual daily move of that time
// (recent days count most: each day before counts 6% less, the usual RiskMetrics weight). So a calm week and a wild week are
// compared fairly, and an old crash fades. Closed days only.
const SWING=30,KEEP=.94,CASES=200,past=new WeakMap();
function swings(days,now,ahead){
 const today=dayKey(now),key=today+":"+ahead;let c=past.get(days);if(!c)past.set(days,c={});
 if(c[key]!==undefined)return c[key];
 const d=Object.keys(days).filter(k=>k<today).sort(),r=d.map((k,i)=>i?Math.log(days[k].c/days[d[i-1]].c):0),low=[],high=[];let usual=null,sum=0,weight=0;
 for(let i=1;i<d.length;i++){
  sum=KEEP*sum+r[i]**2;weight=KEEP*weight+1;usual=Math.sqrt(sum/weight);
  if(i<SWING||i+ahead>=d.length||!(usual>0))continue;
  const next=d.slice(i+1,i+ahead+1).map(k=>days[k]),at=days[d[i]].c;
  low.push(Math.log(Math.min(...next.map(v=>v.l))/at)/usual);high.push(Math.log(Math.max(...next.map(v=>v.h))/at)/usual);
 }
 low.sort((a,b)=>a-b);high.sort((a,b)=>a-b);
 return c[key]=low.length>=CASES&&usual>0?{low,high,usual}:null;
}
// The share of past cases in which the price fell to the limit within 48 hours. null: too few past days.
function chance48(days,price,limit,now){
 if(price<=limit)return 1;
 const s=swings(days,now,2);if(!s||!num(limit)||!num(price))return null;
 const need=Math.log(limit/price)/s.usual;
 return s.low.filter(v=>v<=need).length/s.low.length;
}
// The next 24 hours: 9 of 10 past days did not go under "low", and 9 of 10 did not go over "high".
function range24(days,price,now){
 const s=swings(days,now,1);if(!s||!num(price))return null;
 const at=(a,q)=>a[Math.round(q*(a.length-1))];
 return{low:price*Math.exp(at(s.low,.1)*s.usual),high:price*Math.exp(at(s.high,.9)*s.usual)};
}
const chanceText=p=>p<.01?"under 1%":p>.99?"over 99%":Math.round(p*100)+"%";
const DEFAULTS={more:{},orders:{},coins:true,order:0,orderAt:0,deadline:"sunday",budget:15,move:3,quiet:false,week:true,zone:true,level:true,trend:true,big:true,bottom:true,tz:"UTC"};
// Only known settings, each of its own kind.
function settings(x){
 const o={...DEFAULTS};
 for(const k of["quiet","week","zone","level","trend","big","bottom","coins"])if(typeof x?.[k]==="boolean")o[k]=x[k];
 if([10,15,20].includes(x?.budget))o.budget=x.budget;
 if([2,3,4,5].includes(x?.move))o.move=x.move;
 if(["sunday","none"].includes(x?.deadline))o.deadline=x.deadline;
 if(num(x?.order)&&x.order<1e7)o.order=x.order;
 if(num(x?.orderAt))o.orderAt=x.orderAt;
 o.orders={};
 for(const c of ALTS){const v=x?.orders?.[c];if(num(v?.price)&&v.price<1e7)o.orders[c]={price:v.price,at:num(v.at)?v.at:0};}
 // One order of a coin is in order/orderAt or orders; more of the same coin are here, so an older alert program still reads the first.
 o.more={};
 for(const c of Object.keys(DIPS)){const list=(Array.isArray(x?.more?.[c])?x.more[c]:[]).filter(v=>num(v?.price)&&v.price<1e7).slice(0,MAX_ORDERS-1).map(v=>({price:v.price,at:num(v.at)?v.at:0}));if(list.length)o.more[c]=list;}
 if(typeof x?.tz==="string"){try{new Intl.DateTimeFormat("en-GB",{timeZone:x.tz});o.tz=x.tz;}catch(e){/* stays UTC */}}
 return o;
}
// All the open orders of one coin in the settings of a phone, highest price first.
const ordersOf=(set,coin)=>[coin==="BTC"?set.order&&{price:set.order,at:set.orderAt}:set.orders[coin],...(set.more?.[coin]||[])].filter(Boolean).sort((a,b)=>b.price-a.price);
const orderKey=o=>o.at+":"+o.price;
// Which orders are reached or close now, and of those which were not told yet. seen: the keys already told.
function watch(list,price,lowOf,seen,test){
 const old=[].concat(seen||[]),now=list.filter(o=>test(price,lowOf(o),o.price)),fresh=now.filter(o=>!old.includes(orderKey(o)));
 return{fresh,keys:list.map(orderKey).filter(k=>old.includes(k)||fresh.some(o=>orderKey(o)===k))};
}
const reached=(price,low,limit)=>Math.min(price,low??price)<=limit;
const prices=list=>list.map(o=>usd(o.price)).join(" and ");
const localHour=(now,tz)=>Number(new Intl.DateTimeFormat("en-GB",{timeZone:tz,hour:"2-digit",hourCycle:"h23"}).format(new Date(now)));
const usd=money;
const quiet=(set,now)=>{const h=localHour(now,set.tz);return set.quiet&&(h>=23||h<7);};
// The messages due now for one phone. state: what was already sent. It returns the messages and the new state.
// hour: {price: now, before: one hour ago} or null. bottom: points of the bottom signal, or null.
function alerts({state,set,s,now,done,adv,hour,bottom,low,lows,coins=[],days}){
 const st={...state},out=[],week=weekId(now),h=localHour(now,set.tz),day=weekday(now);
 // kind: the setting of this message. until: after this time it is too old to send again.
 // tag: the name of this one alert. The phone shows a repeat of the same tag in the same place, not as a new one.
 const send=(kind,title,body,hours=24)=>out.push({kind,title,body,week,until:now+hours*HOUR,tag:kind+":"+now+":"+out.length});
 // A message about an open order stays due after the weekly buy is marked as done.
 const sendOrder=(kind,title,body)=>{send(kind,title,body);out.at(-1).order=true;};
 const odds=(d,price,limit)=>{const p=d?chance48(d,price,limit,now):null;return p===null?"":" Chance that the Hyperliquid price reaches it within 48 hours: "+chanceText(p)+".";};
 if(quiet(set,now))return{out,state:st}; // nothing is marked as sent: it comes after the night if it still holds
 // The highest order of Bitcoin is the one that follows the weekly routine; lower ones only wait.
 const buy="$"+set.budget,list=ordersOf(set,"BTC"),order=list[0]?.price||0,open=set.deadline!=="none",near=order&&Math.abs(order/s.line-1)<=NEAR;
 if(set.week&&done!==week){
  // One weekly message at a time. "Buy now" replaces the plan of the week; the Sunday deadline is sent at any hour.
  const before=out.length;
  if(adv.act==="buy"&&st.buy!==week&&(h>=9||adv.code==="deadline")){st.buy=st.plan=week;send("week","Buy now: "+buy+" of Bitcoin",adv.why+" Price "+usd(s.price)+"."+(order&&s.price>order?" Cancel your "+usd(order)+" order first.":""),adv.code==="deadline"?6:24);}
  else if(st.plan!==week&&day===0&&h>=9){st.plan=week;send("week","This week: "+buy+" of Bitcoin",(!order?"Place a limit buy at "+usd(s.line)+" on Revolut X":near?"Keep your limit buy at "+usd(order)+" on Revolut X":"Move your limit buy from "+usd(order)+" to "+usd(s.line)+" on Revolut X")+" (5% under Monday's price). "+(open?"If it is not filled, you buy on Sunday evening.":"There is no deadline."));}
  // Sunday, one reminder: a buy that was due and is not marked, or the last day of an order that is still open.
  if(open&&day===6&&h>=9&&st.missed!==week&&out.length===before){st.missed=week;
   if(st.buy===week)send("week","This week's buy is missing","Buy "+buy+" today, then tap Done in the app.");
   else send("week","Last day: "+buy+" of Bitcoin","Keep your limit order today. If it is not filled by Sunday 18:00 UTC, buy at the market price.");}
 }
 // Every open Bitcoin order is watched, also when the weekly buy is done: an extra order can still fill.
 if(set.week){
  const low1=o=>lows?.[orderKey(o)]??low,hit=watch(list,s.price,low1,st.hit,reached),near1=watch(list,s.price,low1,st.near,isClose);
  if(hit.fresh.length){st.hit=hit.keys;sendOrder("week","The price reached your limit",prices(hit.fresh)+": check Revolut X. If it filled, tap Filled in the app.");}
  if(near1.fresh.length){st.near=near1.keys;sendOrder("week","Bitcoin is getting close to your limit","Price "+usd(s.price)+", your limit "+prices(near1.fresh)+"."+odds(days,s.price,near1.fresh[0].price)+" Review it on Revolut X.");}
 }
 // The limit orders of the other coins: reached, getting close, or on Monday a line that moved. coins: {coin, price, line, low}.
 if(set.coins){
  st.coins={...st.coins};
  for(const c of coins){
   const mine=ordersOf(set,c.coin),o=mine[0];if(!o)continue;
   const x={...st.coins[c.coin]},name=NAMES[c.coin],lowOf=v=>c.lows?.[orderKey(v)]??c.low,hit=watch(mine,c.price,lowOf,x.hit,reached),near=watch(mine,c.price,lowOf,x.near,isClose);
   if(hit.fresh.length){x.hit=hit.keys;send("coins",name+": the price reached your limit",prices(hit.fresh)+": check Revolut X. If it filled, tap Filled in the app.");}
   if(near.fresh.length){x.near=near.keys;send("coins",name+" is getting close to your limit","Price "+usd(c.price)+", your limit "+prices(near.fresh)+"."+odds(c.days,c.price,near.fresh[0].price)+" Review it on Revolut X.");}
   else if(!hit.fresh.length&&!reached(c.price,lowOf(o),o.price)&&day===0&&h>=9&&x.week!==week){x.week=week;if(Math.abs(o.price/c.line-1)>NEAR)send("coins",name+": move your limit","From "+usd(o.price)+" to "+usd(c.line)+" on Revolut X ("+(DIPS[c.coin]*100).toFixed(1)+"% under Monday's price). No forced buy for this coin.");}
   st.coins[c.coin]=x;
  }
 }
 const z=zone(s);
 if(set.zone&&st.zone&&st.zone!==z)send("zone","Bitcoin is now in the zone: "+ZONE[z],"Price "+usd(s.price)+". Your weekly amount does not change.");
 st.zone=z;
 // Levels and the 50-day average count on the daily close.
 const closeDay=dayKey(now-DAY);
 if(st.closed!==closeDay){
  if(st.closed){
   if(set.level)for(const l of levels(s))if(l.id!=="low"&&(s.prevClose>=l.price)!==(s.lastClose>=l.price))send("level","Level crossed: "+usd(l.price),"The day closed "+(s.lastClose>=l.price?"above":"below")+" it. "+l.name+".");
   if(set.trend&&(s.prevClose>=s.prev50)!==(s.lastClose>=s.ma50))send("trend","Short-term trend: "+(s.lastClose>=s.ma50?"up":"down"),"The day closed "+(s.lastClose>=s.ma50?"above":"below")+" the 50-day average, "+usd(s.ma50)+".");
  }
  st.closed=closeDay;
 }
 const move=hour&&num(hour.before)?(hour.price/hour.before-1)*100:0;
 if(set.big&&Math.abs(move)>=set.move&&!(now-st.moved<6*HOUR)){st.moved=now;send("big","Bitcoin "+(move>0?"+":"−")+Math.abs(move).toFixed(1)+"% in 1 hour",usd(hour.before)+" → "+usd(hour.price)+". Open the app before you act.",2);}
 const strong=num(bottom)&&bottom>=7;
 if(set.bottom&&strong&&st.strong===false)send("bottom","Bottom signal is now strong",bottom+" of 10 signs. For spare money only; the price can still fall further.");
 if(bottom!==null&&bottom!==undefined)st.strong=strong;
 return{out,state:st};
}
// A message that did not arrive is sent again, unless it is too old, switched off, or about a buy that is made.
function waiting(queue,set,now,done,next=[]){const newer=next.some(m=>m.kind==="week"&&!m.order);return(Array.isArray(queue)?queue:[]).filter(m=>now<m.until&&set[m.kind]&&!(m.kind==="week"&&!m.order&&(newer||m.week!==weekId(now)||done===m.week)));}
// The 26-week trial of the news rule: the first buy of the week with it (price) and without it (base). Only the news rule differs.
// A dip buy is a limit order, so it counts at the dip line. The trial always uses the Sunday deadline, whatever a phone chose.
function trialWeek(row,s,now,bad,change24){
 const out={monday:s.weekOpen,price:null,why:null,base:null,...row},buy=news=>advice({s,now,done:"",bad:news,event:null,change24});
 for(const[key,a]of[["price",buy(bad)],["base",buy(false)]])if(out[key]===null&&a.act==="buy"){out[key]=a.code==="dip"?s.line:s.price;if(key==="price")out.why=a.code;}
 return out;
}
globalThis.CPX={HOUR,DAY,DIP,DIPS,NAMES,ALTS,MAX_ORDERS,ordersOf,orderKey,money,isClose,orderStep,lowSince,entryDay,fallWeeks,chance48,range24,chanceText,weekId,weekday,dayKey,stats,zone,ZONE,levels,change24,badNews,bigEvent,advice,settings,DEFAULTS,alerts,quiet,waiting,trialWeek};
})();
