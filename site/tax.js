"use strict";
// The Tax page: the rules in Spain, and an estimate of the tax before a sale. It uses the portfolio files of this browser; no amount leaves the device.
const ES_BRACKETS=[[6000,.19],[50000,.21],[200000,.23],[300000,.27],[Infinity,.30]];
function esTax(base){let tax=0,low=0;for(const[top,rate]of ES_BRACKETS){if(base<=low)break;tax+=(Math.min(base,top)-low)*rate;low=top;}return tax;}
// A net loss takes away at most 25% of interest and dividends. The rest is carried to a later year.
function esSavings(gains,income){
 if(gains>=0)return{tax:esTax(gains+income),carry:0};
 const used=Math.min(-gains,income*.25);return{tax:esTax(income-used),carry:-gains-used};
}
// Takes a quantity from the oldest lots. The lots passed in do not change.
function esTake(lots,qty){
 let need=qty,cost=0,est=0;const left=[];
 for(const l of lots){const n=Math.min(l.q,Math.max(need,0)),part=n*l.cost/l.q;cost+=part;if(l.est)est+=part;need-=n;if(l.q-n>1e-10)left.push({q:l.q-n,cost:l.cost*(l.q-n)/l.q,est:l.est});}
 return{cost,est,short:Math.max(need,0),left};
}
// The open lots of each coin, oldest first, over all apps together (the Spanish rule). The files must already be in euros.
// A move between the two apps is not a sale: the lots stay, and only the coins lost on the way leave them.
// A reward is the only row that adds coins and paid nothing. Its value of that day is taxed as income, and is then the cost of these coins.
// The saved files do not keep the kind of a reward, and the kind decides the tax base: the page never adds this income by itself.
// "price" gives the euro price of a coin on a day, or 0. Without it the cost is not known: the coin is marked and never valued at zero.
function esLots(files,time,year,price){
 const rows=ledger(files).filter(r=>r.t<=time),arrived=new Map(),lots={},missing={},unpriced={};let sales=0,rewards=0;
 for(const r of rows)if(r.pair&&r.x[4]==="in")arrived.set(r.pair,r.x[2]);
 for(const{x,t,pair}of rows){
  const[,coin,q,paid,move]=x,have=lots[coin]??=[];
  if(pair&&move==="in")continue;
  if(q>0){
   let cost=paid||0;
   if(paid===0&&!move){cost=q*price(coin,t.slice(0,10));if(!(cost>0)){unpriced[coin]=true;cost=0;}else if(t.slice(0,4)===year)rewards+=cost;}
   have.push({q,cost,est:move==="in"});continue;
  }
  const out=pair&&move==="out"?Math.max(0,-q-(arrived.get(pair)||0)):-q;
  if(!pair&&move===""&&t.slice(0,4)===year)sales++;
  const r=esTake(have,out);lots[coin]=r.left;if(r.short>1e-6)missing[coin]=true;
 }
 return{lots,missing,unpriced,sales,rewards};
}
// A typed number. "60.000" can be sixty or sixty thousand: for money it is refused, never guessed.
function taxNumber(s,money){
 const t=String(s??"").trim();if(!t)return null;
 if(!/^-?\d+([.,]\d+)?$/.test(t)||(money&&/[1-9]\d*[.,]\d{3}$/.test(t)))return NaN;
 return Number(t.replace(",","."));
}
const euro=v=>(v<0&&Math.round(v*100)?"−":"")+"€"+Math.abs(v).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const taxState=ui=>ui.tax??={coin:"",qty:"",price:"",other:"",income:""};
// What the page needs for the calculator, or the reason why it cannot calculate.
function taxBase(ui,now){
 const files=pfFiles(ui),add='<button class="up2" data-go="settings">Your files</button>';
 if(!files.length)return{why:'Add your Revolut and Neverless files to see the tax on a sale.</p>'+add};
 if(files.some(oldFile))return{why:'Add your Revolut file again one time, to get your cost in euros.</p>'+add};
 if(!ui.px?.fx||now-ui.px.at>LATE_MS)return{why:ui.pxError?'No price or euro rate now. The app tries again by itself.</p>':'Reading the prices and euro rates…</p>'};
 try{
  const price=(c,d)=>{const usd=ui.px.candles?.[c]?.[d]?.c??(d===dayOf(now)?ui.px.live[c]?.[0]:0);return usd>0?usd/rateOf(ui.px.fx,d,"EUR"):0;};
  const day=second(now),x=esLots(inEuros(files,ui.px.fx),day,day.slice(0,4),price),rate=rateOf(ui.px.fx,dayOf(now),"EUR"),coins=HELD.filter(c=>x.lots[c]?.length&&ui.px.live[c]);
  if(!coins.length)return{why:'There is no coin to sell in your files.</p>'};
  const s=taxState(ui),coin=coins.includes(s.coin)?s.coin:coins[0];
  return{...x,coins,coin,live:ui.px.live[coin][0]/rate,year:day.slice(0,4)};
 }catch(e){return{why:esc(e.message)+'</p>'};}
}
function taxResult(ui,now){
 const b=taxBase(ui,now);if(b.why)return"";
 const s=taxState(ui),lots=b.lots[b.coin],held=lots.reduce((a,l)=>a+l.q,0),
  qty=taxNumber(s.qty,false)??held,price=taxNumber(s.price,true)??b.live,other=taxNumber(s.other,true)??0,income=taxNumber(s.income,true)??0;
 const amountText=v=>v.toLocaleString("en-US",{maximumFractionDigits:8}),warn=t=>'<p class="ex"><b class="w">'+t+'</b></p>';
 if(![qty,price,other,income].every(finite)||!(qty>0)||!(price>0)||income<0)return warn("Check the numbers. Write money without a thousands mark: 60000, not 60.000.");
 if(qty>held*(1+1e-9))return warn("You have "+amountText(held)+" "+b.coin+". Enter that or less.");
 // A reward without a price has no known cost: no number is shown.
 const noPrice=HELD.filter(c=>b.unpriced[c]);
 if(noPrice.length)return warn("No estimate: there is no price for the day of a "+noPrice.join(", ")+" reward, so its cost is not known.");
 const r=esTake(lots,qty),money=qty*price,gain=money-r.cost,was=esSavings(other,income),after=esSavings(other+gain,income),extra=after.tax-was.tax;
 const line=(n,v,c="")=>'<div class="pn"><span>'+n+'</span><b class="'+c+'">'+v+'</b></div>';
 return(b.missing[b.coin]?warn("Your files sell more "+b.coin+" than they buy. This result is not reliable: add the older file."):"")+
  (r.est>.005?warn("Not reliable: some of these coins came from outside your two apps. "+euro(r.est)+" of the cost is their price on the day they arrived, not what you paid."):"")+
  line("You sell "+amountText(qty)+" of "+amountText(held)+" "+b.coin,euro(money))+line("Cost of the oldest coins (FIFO)",euro(r.cost))+
  line(gain<0?"Loss on this sale":"Gain on this sale",euro(gain),gain<0?"d":"u")+line("Tax change in "+b.year,(extra>0.005?"+":"")+euro(extra),"w")+line("Money left after that tax",euro(money-extra))+
  (after.carry>0?line("Loss to carry to a later year",euro(after.carry)):"")+
  (b.rewards>.005?warn("Your rewards in "+b.year+" are worth "+euro(b.rewards)+". Their own tax is not in this estimate. Add the part that is staking or interest to the interest field."):"")+
  (gain<0?warn("If you buy "+b.coin+" again within a year, this loss can be delayed."):"");
}
function taxPage(d,ui,now){
 const b=taxBase(ui,now),s=taxState(ui);
 const field=(key,name,hint)=>'<label class="tf">'+name+'<input data-tax="'+key+'" inputmode="decimal" autocomplete="off" value="'+esc(s[key])+'" placeholder="'+esc(hint)+'"></label>';
 const head='<div class="k"><strong>Before you sell</strong></div>';
 const calc=b.why?card(head+'<p class="p">'+b.why):card(head+
  '<div class="four" style="margin-top:10px">'+b.coins.map(c=>'<button class="chip'+(c===b.coin?" on":"")+'" data-taxcoin="'+c+'" aria-pressed="'+(c===b.coin)+'">'+c+'</button>').join("")+'</div>'+
  field("qty","Quantity to sell","All")+field("price","Price per coin in euros",b.live.toFixed(b.live>=100?0:4)+" (now)")+
  field("other","Gains or losses already made in "+b.year+", in euros","0")+field("income","Interest and dividends in "+b.year+", in euros","0")+
  (b.sales?'<p class="ex"><b class="w">Your files have '+b.sales+' line'+(b.sales>1?"s":"")+' in '+b.year+' that sell, swap or pay with coins.</b> Their gain is not added by itself: enter it above.</p>':"")+
  '<div id="taxout" aria-live="polite">'+taxResult(ui,now)+'</div>');
 const qa=list=>list.map(([q,a])=>'<div class="qa"><b>'+q+'</b><p>'+a+'</p></div>').join("");
 return calc+
  card('<div class="k"><strong>Euros, dollars or a stablecoin?</strong></div>'+qa([
   ["Euros: best if you need money","The gain is taxed one time, and there is no currency risk."],
   ["US dollars in Revolut","The gain on the coin is taxed the same as with euros. Changing the dollars to euros later can make a second gain or loss from the exchange rate."],
   ["A stablecoin (USDC, USDT, EURC)","It does not avoid tax: the swap is taxed like a sale. Leaving the stablecoin is a second event for tax."]]))+
  card('<div class="k"><strong>The rules in Spain</strong></div>'+qa([
   ["When is there tax?","When you sell, swap or pay with a coin. Buying and holding is not taxed."],
   ["How much?","On the savings base of one year: 19% up to €6,000, 21% up to €50,000, 23% up to €200,000, 27% up to €300,000, 30% above."],
   ["Rewards and interest in crypto","Their value in euros on the day you get them is taxed that year. Staking or interest can count as savings income; other rewards go to the general base, with other rates. The page does not calculate that tax. It uses that value as the cost of these coins, so you must declare it."],
   ["Which coins do I sell?","The oldest first (FIFO), over all your apps and wallets together."],
   ["Losses","They take away gains. A loss that is left can take away up to 25% of interest and dividends, and then waits up to 4 years."],
   ["Buying again after a loss","Buying the same coin again within a year can delay the loss. The law is not clear for crypto."],
   ["When do I pay?","With the income tax return, April to June of the next year."],
   ["Modelo 721 (short version)","A report without tax, January to March. It is about crypto that a company keeps for you and that it does not have to report to Spain: more than €50,000 in total on 31 December. Coins in your own wallet do not count. There are exceptions."]]))+
  '<div class="note">An estimate for a tax resident of Spain, not for the Basque Country or Navarre. It counts only BTC, ETH, LINK, HYPE and SOL from your files, and it needs your files from the first purchase. Rules checked on 1 January 2027 in tax guides, not in the law text. This is not tax advice: ask a tax adviser before a large sale.</div>';
}
if(globalThis.document?.addEventListener){
 // Typing changes only the result: a new page would close the keyboard.
 document.addEventListener("input",e=>{const k=e.target.dataset?.tax;if(!k)return;taxState(ui)[k]=e.target.value;const out=el("taxout");if(out)out.innerHTML=taxResult(ui,Date.now());});
 document.addEventListener("click",e=>{const c=e.target.closest("button")?.dataset.taxcoin;if(!c)return;Object.assign(taxState(ui),{coin:c,qty:"",price:""});draw();});
 draw();
}
