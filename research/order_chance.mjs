// How often were the 48-hour chance to reach a price and the 24-hour low and high of the Buy plan right? (owner request, 2 Jan 2027)
//   node research/order_chance.mjs
// The same functions as the app (site/rules.js), on Hyperliquid daily prices. Each day uses only the days before it.
// Only days before 2024 are read: later prices belong to the sealed test.
await import("../site/rules.js");
const{chance48,range24,dayKey,DAY}=globalThis.CPX;
const END=Date.parse("2024-01-01T00:00:00Z");
for(const coin of["BTC","ETH","LINK","SOL"]){ // HYPE has no prices before 2024
 const res=await fetch("https://api.hyperliquid.xyz/info",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({type:"candleSnapshot",req:{coin,interval:"1d",startTime:Date.parse("2020-08-01T00:00:00Z"),endTime:END-1}})});
 if(!res.ok)throw new Error("HTTP "+res.status);
 const all=Object.fromEntries((await res.json()).filter(x=>x.t<END).map(x=>[dayKey(x.t),{h:+x.h,l:+x.l,c:+x.c}])),keys=Object.keys(all).sort();
 const drops=[.01,.02,.05,.1],said=drops.map(()=>0),was=drops.map(()=>0),held={low:0,high:0,both:0};let n=0;
 for(let i=0;i+2<keys.length;i++){
  const now=Date.parse(keys[i])+DAY,price=all[keys[i]].c,days=Object.fromEntries(keys.slice(0,i+1).map(k=>[k,all[k]]));
  const r=range24(days,price,now);if(!r)continue;
  const next=all[keys[i+1]],low=Math.min(next.l,all[keys[i+2]].l);n++;
  drops.forEach((d,j)=>{said[j]+=chance48(days,price,price*(1-d),now);was[j]+=low<=price*(1-d);});
  held.low+=next.l>=r.low;held.high+=next.h<=r.high;held.both+=next.l>=r.low&&next.h<=r.high;
 }
 const p=v=>(v/n*100).toFixed(0)+"%";
 console.log(coin,"days",n,"| 48 h fall:",drops.map((d,j)=>d*100+"% said "+p(said[j])+" was "+p(was[j])).join("; "),"| 24 h: low held",p(held.low),"high held",p(held.high),"both",p(held.both));
}
