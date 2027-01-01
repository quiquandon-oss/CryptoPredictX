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
 let need=qty,cost=0,est=0,unk=false;const left=[];
 for(const l of lots){const n=Math.min(l.q,Math.max(need,0)),part=n*l.cost/l.q;cost+=part;if(n>0){if(l.est)est+=part;if(l.unk)unk=true;}need-=n;if(l.q-n>1e-10)left.push({...l,q:l.q-n,cost:l.cost*(l.q-n)/l.q});}
 return{cost,est,unk,short:Math.max(need,0),left};
}
// The open lots of each coin, oldest first, over all apps together (the Spanish rule), and the totals of each year. The files must already be in euros.
// A move between the two apps is not a sale: the lots stay, and only the coins lost on the way leave them.
// "price" gives the euro price of a coin on a day, and "toEur" the euros of some dollars on a day. Both give 0 when they do not know:
// then the year is marked as not complete, and a cost or a value is never taken as zero in silence.
// A line saved by an older version has no kind (x[7]): it is also not complete.
function esLots(files,time,price,toEur){
 const rows=ledger(files).filter(r=>r.t<=time),arrived=new Map(),lots={},missing={},unpriced={},years={},losses=[];
 const year=t=>years[t.slice(0,4)]??={gain:0,sales:0,savings:0,other:0,unknown:false,est:false};
 for(const r of rows)if(r.pair&&r.x[4]==="in")arrived.set(r.pair,r.x[2]);
 for(const{x,t,pair}of rows){
  const[,coin,q,paid,move,,,kind,value]=x,have=lots[coin]??=[],day=t.slice(0,10);
  if(pair&&move==="in")continue;
  if(q>0){
   let cost=paid||0,unk=false;
   if(paid===0&&!move){ // a reward: its value of the day is income, and then its cost
    cost=q*price(coin,day);const y=year(t);
    if(!(cost>0)){unpriced[coin]=true;unk=y.unknown=true;cost=0;}
    else if(kind===undefined)y.unknown=true;
    else y[kind==="staking"||kind==="interest"?"savings":"other"]+=cost;
   }
   have.push({q,cost,est:move==="in",unk});continue;
  }
  const out=pair&&move==="out"?Math.max(0,-q-(arrived.get(pair)||0)):-q,r=esTake(have,out);
  lots[coin]=r.left;if(r.short>1e-6)missing[coin]=true;
  if(pair||move==="out")continue;
  const y=year(t);
  if(r.short>1e-6||r.unk)y.unknown=true;
  if(r.est>.005)y.est=true;
  if(kind===undefined)y.unknown=true;
  // A fee paid in a coin is a disposal of that coin at its price of the day. The fee is not taken off as a cost: the tax can be a little higher, never lower.
  else if(kind==="fee"){const eur=-q*price(coin,day);if(eur>0)y.gain+=eur-r.cost;else y.unknown=true;}
  else{y.sales++;const eur=value>=0&&value!==null?toEur(value,x[5]||day):0;if(eur>0||value===0){y.gain+=eur-r.cost;if(eur<r.cost-.005)losses.push({coin,t,y});}else y.unknown=true;}
 }
 // A loss on a coin that is acquired again within a year is counted later (art. 33.5 e). The page only warns: it does not move the loss.
 for(const{coin,t,y}of losses){const end=String(Number(t.slice(0,4))+1)+t.slice(4);if(rows.some(r=>r.x[1]===coin&&r.x[2]>0&&!r.x[4]&&r.t>t&&r.t<=end))y.rebuy=true;}
 // Interest and rewards in money or stablecoins.
 for(const f of files)for(const[t,name,q,,kind]of f.cash||[]){
  if(t>time)continue;const y=year(t),eur=name==="EUR"||name==="EURC"?q:["USD","USDC","USDT"].includes(name)?toEur(q,t.slice(0,10)):0;
  if(eur>0)y[kind==="reward"?"other":"savings"]+=eur;else y.unknown=true;
 }
 return{lots,missing,unpriced,years};
}
const REBUY="A coin sold at a loss was acquired again within a year. That loss counts only later, so the tax here can be too low.";
const NO_YEAR={gain:0,sales:0,savings:0,other:0,unknown:false,est:false};
// One year with the losses of earlier years: [year of the loss, amount]. A loss lasts for the four years that follow its own (art. 49).
// It takes away gains first, oldest loss first, and then what is left of the 25% of interest and dividends.
function esYear(old,v,year){
 const losses=old.filter(([y])=>year-y<=4).map(l=>[...l]);
 let gain=Math.max(v.gain,0),income=Math.max(v.savings*.25-Math.max(-v.gain,0),0),used=0,off=0;
 for(const l of losses){const n=Math.min(l[1],gain);l[1]-=n;gain-=n;used+=n;}
 for(const l of losses){const n=Math.min(l[1],income);l[1]-=n;income-=n;off+=n;}
 const r=esSavings(v.gain-used,v.savings-off),left=losses.filter(l=>l[1]>.000001);
 if(r.carry>0)left.push([Number(year),r.carry]);
 return{used:used+off,tax:r.tax,left,carry:r.carry};
}
function esLosses(years,year){
 let losses=[];
 for(const y of Object.keys(years).filter(y=>y<year).sort())losses=esYear(losses,years[y],Number(y)).left;
 return losses;
}
// An earlier year that is not complete and whose losses can still count in "year".
const esGapBefore=(years,year)=>Object.keys(years).some(y=>y<year&&year-y<=4&&years[y].unknown);
// Losses of earlier years that are still to use when "year" starts.
const esCarry=(years,year)=>esLosses(years,year).filter(([y])=>year-y<=4).reduce((a,l)=>a+l[1],0);
// The order that gives the lowest tax for the money: each time, the oldest lots of the coin whose next lots have the smallest gain for each euro.
// Inside a coin the oldest lots always go first, so a cheap lot behind an expensive one is taken together with it.
function esOrder(lots,prices){
 const rest=Object.fromEntries(Object.keys(prices).map(c=>[c,lots[c]||[]])),out=[];
 for(;;){
  let best=null;
  for(const[c,have]of Object.entries(rest)){let value=0,cost=0;for(let i=0;i<have.length;i++){value+=have[i].q*prices[c];cost+=have[i].cost;const ratio=(value-cost)/value;if(!best||ratio<best.ratio-1e-12)best={ratio,c,n:i+1};}}
  if(!best)return out;
  for(const l of rest[best.c].slice(0,best.n))out.push({coin:best.c,q:l.q});
  rest[best.c]=rest[best.c].slice(best.n);
 }
}
// What to sell for "value" euros: the same share of each coin, or in the order of the lowest tax.
function esSplit(value,lots,prices,order){
 const held=Object.fromEntries(Object.keys(prices).map(c=>[c,(lots[c]||[]).reduce((a,l)=>a+l.q,0)])),total=Object.keys(prices).reduce((a,c)=>a+held[c]*prices[c],0),share=Math.min(1,value/total);
 if(!order)return Object.fromEntries(Object.keys(prices).map(c=>[c,held[c]*share]));
 const out={};let left=Math.min(value,total);
 for(const{coin,q}of order){if(left<=1e-9)break;const n=Math.min(q,left/prices[coin]);out[coin]=(out[coin]||0)+n;left-=n*prices[coin];}
 return out;
}
// The tax effect of selling these quantities. "base" has the gains and the income that the year already has.
function esSale(sell,lots,prices,base){
 let money=0,cost=0,est=0,unk=false;const parts=[];
 for(const[coin,qty]of Object.entries(sell)){if(!(qty>0))continue;const r=esTake(lots[coin],qty);money+=qty*prices[coin];cost+=r.cost;est+=r.est;unk||=r.unk;parts.push({coin,qty,value:qty*prices[coin]});}
 const gain=money-cost,was=esSavings(base.gain,base.income),after=esSavings(base.gain+gain,base.income),extra=after.tax-was.tax;
 return{money,cost,est,unk,gain,extra,keep:money-extra,carry:after.carry,parts};
}
// A typed number. "60.000" can be sixty or sixty thousand: for money it is refused, never guessed.
function taxNumber(s,money){
 const t=String(s??"").trim();if(!t)return null;
 if(!/^-?\d+([.,]\d+)?$/.test(t)||(money&&/[1-9]\d*[.,]\d{3}$/.test(t)))return NaN;
 return Number(t.replace(",","."));
}
const euro=v=>(v<0&&Math.round(v*100)?"−":"")+"€"+Math.abs(v).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const taxState=ui=>ui.tax??={mode:"coin",coin:"",pct:100,qty:"",price:"",eur:"",way:"same",other:"",income:""};
const coinText=v=>v.toLocaleString("en-US",{maximumFractionDigits:8}),shortCoin=v=>String(+v.toFixed(8));
const taxWarn=t=>'<p class="ex"><b class="w">'+t+'</b></p>',taxLine=(n,v,c="")=>'<div class="pn"><span>'+n+'</span><b class="'+c+'">'+v+'</b></div>';
const taxFold=(ui,id,title,body)=>'<details class="info" data-grp="'+id+'"'+(ui.open?.includes(id)?" open":"")+'><summary>'+title+'</summary>'+body+'</details>';
// A file from an older version does not have the kinds of rewards and the values of sales.
const taxOld=files=>files.some(f=>f.cash===undefined||f.rows.some(x=>x[7]===undefined));
// What the page needs for the calculator, or the reason why it cannot calculate.
function taxBase(ui,now){
 const files=pfFiles(ui),add='<button class="up2" data-go="settings">Your files</button>';
 if(!files.length)return{why:'Add your Revolut and Neverless files to see the tax on a sale.</p>'+add};
 if(files.some(oldFile))return{why:'Add your Revolut file again one time, to get your cost in euros.</p>'+add};
 if(!ui.px?.fx||now-ui.px.at>LATE_MS)return{why:ui.pxError?'No price or euro rate now. The app tries again by itself.</p>':'Reading the prices and euro rates…</p>'};
 try{
  const toEur=(usd,d)=>{try{return usd/rateOf(ui.px.fx,d,"EUR");}catch(e){return 0;}};
  const price=(c,d)=>{const usd=ui.px.candles?.[c]?.[d]?.c??(d===dayOf(now)?ui.px.live[c]?.[0]:0);return usd>0?toEur(usd,d):0;};
  const day=second(now),year=day.slice(0,4),x=esLots(inEuros(files,ui.px.fx),day,price,toEur),rate=rateOf(ui.px.fx,dayOf(now),"EUR");
  const held=Object.fromEntries(HELD.map(c=>[c,(x.lots[c]||[]).reduce((a,l)=>a+l.q,0)])),coins=HELD.filter(c=>held[c]>1e-9&&ui.px.live[c]);
  const noQuote=HELD.filter(c=>held[c]>1e-9&&!(ui.px.live[c]?.[0]>0));
  if(noQuote.length)return{why:'No price now for '+noQuote.join(", ")+', so your total would be wrong. The app tries again by itself.</p>'};
  const live=Object.fromEntries(coins.map(c=>[c,ui.px.live[c][0]/rate]));
  const noCarry=esGapBefore(x.years,year),carry=noCarry?0:esCarry(x.years,year),lateLoss=Object.values(x.years).some(y=>y.rebuy);
  return{...x,coins,held,live,year,carry,noCarry,lateLoss,old:taxOld(files),at:ui.px.at,total:coins.reduce((a,c)=>a+held[c]*live[c],0)};
 }catch(e){return{why:esc(e.message)+'</p>'};}
}
const taxCoin=(b,s)=>b.coins.includes(s.coin)?s.coin:b.coins[0];
// The gains and income that this year already has: from the files, plus what is typed.
function taxYear(b,s){
 const y=b.years[b.year]||NO_YEAR,other=taxNumber(s.other,true)??0,income=taxNumber(s.income,true)??0;
 return{y,gain:y.gain+other-b.carry,income:y.savings+income,ok:finite(other)&&finite(income)&&income>=0};
}
// Why there is no tax figure: a figure from incomplete records would look exact and be wrong.
function taxGap(b){
 if(b.old)return"Add your Revolut and Neverless files again one time.";
 if(b.years[b.year]?.unknown)return"Your files are not complete for "+b.year+": a value, a cost or an older purchase is missing.";
 return b.noCarry?"An earlier year is not complete in your files, so its losses are not known.":"";
}
function taxResult(ui,now,b=taxBase(ui,now)){
 if(b.why||!b.coins.length)return"";
 const s=taxState(ui),base=taxYear(b,s),bad=taxWarn("Check the numbers. Write money without a thousands mark: 60000, not 60.000.");
 if(!base.ok)return bad;
 const noPrice=HELD.filter(c=>b.unpriced[c]);
 if(noPrice.length)return taxWarn("No estimate: there is no price for the day of a "+noPrice.join(", ")+" reward, so its cost is not known.");
 let sale,coins,note="";
 const gap=taxGap(b),none=taxWarn("No tax estimate. "+gap);
 if(gap&&s.mode==="euros")return none;
 if(s.mode==="coin"){
  const c=taxCoin(b,s),held=b.held[c],qty=taxNumber(s.qty,false)??held*s.pct/100,price=taxNumber(s.price,true)??b.live[c];
  if(!(qty>0)||!(price>0))return bad;
  if(qty>held*(1+1e-9))return taxWarn("You have "+coinText(held)+" "+c+". Enter that or less.");
  sale=esSale({[c]:qty},b.lots,{[c]:price},base);coins=[c];
 }else{
  const order=s.way==="low"?esOrder(b.lots,b.live):null,run=v=>esSale(esSplit(v,b.lots,b.live,order),b.lots,b.live,base);
  let value=b.total*s.pct/100;
  if(s.mode==="euros"){
   const need=taxNumber(s.eur,true);
   if(need===null)return'<p class="p">Enter the money that you need.</p>';
   if(!(need>0))return bad;
   let lo=0,hi=b.total;for(let i=0;i<50;i++){const mid=(lo+hi)/2;if(run(mid).keep<need)lo=mid;else hi=mid;}
   value=hi;
   const max=run(b.total).keep;if(need>max+.005){value=b.total;note=taxWarn("All your coins give "+euro(max)+" after tax. That is less than you need.");}
  }
  sale=run(value);coins=sale.parts.map(p=>p.coin);
 }
 const short=coins.filter(c=>b.missing[c]),loss=sale.gain<0;
 if(short.length)return taxWarn("No tax estimate. Your files sell more "+short.join(", ")+" than they buy: add the older file.");
 // With a gap, the money and the gain of this sale are still known, but not the tax.
 if(gap)return'<div class="pn"><span>You receive</span><b>'+euro(sale.money)+'</b></div>'+taxLine(loss?"Loss":"Gain",euro(sale.gain),loss?"d":"u")+none;
 return note+
  '<div class="pn"><span>You receive</span><b>'+euro(sale.money)+'</b></div>'+
  taxLine(loss?"Loss":"Gain",euro(sale.gain),loss?"d":"u")+
  taxLine("Tax change in "+b.year,(sale.extra>.005?"+":"")+euro(sale.extra),"w")+
  '<div class="keep"><span>You keep</span><b>'+euro(sale.keep)+'</b></div><p class="s">An estimate, not a figure for your tax return.</p>'+
  (b.lateLoss?taxWarn(REBUY):"")+
  (s.mode==="coin"?"":'<div class="k" style="margin-top:10px"><strong>Sell</strong></div>'+sale.parts.map(p=>taxLine(coinText(p.qty)+" "+p.coin,euro(p.value))).join(""))+
  (loss?'<p class="s">This loss can take away '+euro(-sale.gain)+' of other gains: '+euro(-sale.gain*.19)+' to '+euro(-sale.gain*.3)+' less tax. Buying the same coin again within a year can delay it.</p>':"")+
  taxFold(ui,"taxcost","Cost of the oldest coins (FIFO): "+euro(sale.cost),'<p>The oldest coins are sold first, over both apps, at the euro rate of each purchase day.'+(sale.carry>.005?" Loss to carry to a later year: "+euro(sale.carry)+".":"")+'</p>')+
  (sale.est>.005?taxFold(ui,"taxest",'<span class="w">⚠ Not reliable: part of the cost is estimated</span>','<p>Some of these coins came from outside your two apps. '+euro(sale.est)+' of the cost is their price on the day they arrived, not what you paid.</p>'):"");
}
// The totals of the year before: for the return that is filed April to June.
function taxSummary(b){
 const year=String(Number(b.year)-1),y=b.years[year],title='<div class="k"><strong>'+year+' summary, for your return</strong></div>';
 if(!y)return card(title+'<p class="p">Your files have no sale and no reward in '+year+'.</p>');
 if(b.old||y.unknown)return card(title+taxWarn(b.old?"Not complete: add your files again to count the sales and rewards of "+year+".":"Not complete: a value, a cost or an older purchase of "+year+" is missing in your files."));
 if(esGapBefore(b.years,year))return card(title+taxWarn("No tax figure: a year before "+year+" is not complete in your files, so the losses that it leaves are not known."));
 const r=esYear(esLosses(b.years,year),y,Number(year)),used=r.used;
 return card(title+taxLine("Sales and swaps",String(y.sales))+taxLine("Gains minus losses",euro(y.gain),y.gain<0?"d":"u")+
  (used>.005?taxLine("Earlier losses used",euro(used)):"")+taxLine("Staking and interest",euro(y.savings))+
  taxLine("Tax on these, savings base",euro(r.tax),"w")+(r.carry>.005?taxLine("Loss to carry to "+b.year,euro(r.carry)):"")+
  (y.other>.005?taxWarn("Other rewards: "+euro(y.other)+". They go to your general base: this tax is not calculated."):"")+
  (Object.keys(b.years).some(k=>k<=year&&b.years[k].rebuy)?taxWarn(REBUY):"")+
  (y.est?taxWarn("Part of a cost is estimated: coins came from outside your two apps."):"")+
  '<p class="s">Bank interest, dividends and shares are not here and can raise the rate. You file and pay April to June '+b.year+'.</p>');
}
function taxPage(d,ui,now){
 const b=taxBase(ui,now),s=taxState(ui);
 const field=(key,name,value,hint="")=>'<label class="tf">'+name+'<input data-tax="'+key+'" inputmode="decimal" autocomplete="off" value="'+esc(value)+'" placeholder="'+esc(hint)+'"></label>';
 const qa=list=>list.map(([q,a])=>'<div class="qa"><b>'+q+'</b><p>'+a+'</p></div>').join("");
 let calc,rest="";
 if(b.why)calc=card('<div class="k"><strong>Before you sell</strong></div><p class="p">'+b.why);
 else{
  const c=taxCoin(b,s),head='<div class="k pk"><strong>Your coins now</strong><span class="s">prices of '+clock(b.at)+'</span></div><div class="big" style="margin:6px 0 10px">'+euro(b.total)+'</div>';
  if(!b.coins.length)calc=card(head+'<p class="p">There is no coin to sell in your files.</p>');
  else{
   const held=b.held[c],qty=s.qty!==""?s.qty:shortCoin(held*s.pct/100),price=s.price!==""?s.price:b.live[c].toFixed(b.live[c]>=1?2:4);
   const pick=s.mode==="euros"?field("eur","Money I need after tax, in euros",s.eur,"for example 500"):
    '<div class="k">Share to sell: <strong id="taxpct">'+s.pct+'%</strong></div><input class="tr" type="range" min="5" max="100" step="5" data-tax="pct" value="'+s.pct+'" aria-label="Share to sell">'+
    '<div class="tq">'+[25,50,75,100].map(p=>'<button class="chip'+(p===s.pct&&s.qty===""?" on":"")+'" data-taxpct="'+p+'">'+p+'%</button>').join("")+'</div>';
   calc=card(head+tabs({coin:"One coin",all:"All coins",euros:"I need €"},s.mode,"data-taxmode","in")+
    (s.mode==="coin"?'<div class="four">'+b.coins.map(k=>'<button class="chip'+(k===c?" on":"")+'" data-taxcoin="'+k+'" aria-pressed="'+(k===c)+'">'+k+'<br><span class="s">€'+Math.round(b.held[k]*b.live[k]).toLocaleString("en-US")+'</span></button>').join("")+'</div>':
     tabs({same:"Same share of each",low:"Lowest tax"},s.way,"data-taxway","in"))+
    pick+
    (s.mode==="coin"?'<div class="t2">'+field("qty","Quantity of "+c,qty)+field("price","Price in euros "+(s.price===""?"(now)":"(typed)"),price)+'</div>'+
     '<button class="help" id="taxlive" data-taxlive="1"'+(s.price===""?" hidden":"")+'>Use the price of now</button>':"")+
    '<div id="taxout" aria-live="polite">'+taxResult(ui,now,b)+'</div>');
  }
  const y=b.years[b.year]||NO_YEAR;
  rest=(b.old?card(taxWarn("Add your Revolut and Neverless files again one time. Then sales, staking and interest are counted by themselves.")+'<button class="up2" data-go="settings">Your files</button>'):"")+
   card('<div class="k"><strong>Already in '+b.year+', from your files</strong></div>'+taxLine("Gains minus losses",euro(y.gain),y.gain<0?"d":"")+taxLine("Staking and interest",euro(y.savings))+
    (b.carry>.005?taxLine("Earlier losses still to use",euro(b.carry)):"")+
    (y.other>.005?taxWarn("Other rewards: "+euro(y.other)+". They go to your general base: this tax is not calculated."):"")+
    (y.unknown&&!b.old?taxWarn("Not complete: a value, a cost or an older purchase is missing in your files."):"")+
    '<div style="margin-top:10px">'+field("other","Gains or losses outside these files, in euros",s.other,"0")+field("income","Bank interest and dividends, in euros",s.income,"0")+'</div>')+
   taxSummary(b);
 }
 return calc+rest+
  card(taxFold(ui,"taxhow","Euros, dollars or a stablecoin?",qa([
   ["Euros: best if you need money","The gain is taxed one time, and there is no currency risk."],
   ["US dollars in Revolut","The gain on the coin is taxed the same as with euros. Changing the dollars to euros later can make a second gain or loss from the exchange rate."],
   ["A stablecoin (USDC, USDT, EURC)","It does not avoid tax: the swap is taxed like a sale. Leaving the stablecoin is a second event for tax."]]))+
  taxFold(ui,"taxrules","The rules in Spain",qa([
   ["When is there tax?","When you sell, swap or pay with a coin. Buying and holding is not taxed."],
   ["How much?","On the savings base of one year: 19% up to €6,000, 21% up to €50,000, 23% up to €200,000, 27% up to €300,000, 30% above."],
   ["Rewards and interest in crypto","Their value in euros on the day you get them is taxed that year. Staking or interest can count as savings income: the page counts them so. Other rewards go to the general base, with other rates, and the page does not calculate that tax. The value is then the cost of these coins, so you must declare it."],
   ["A fee paid in a coin","The page counts it as a sale of that coin at the price of the day. It does not take the fee off as a cost, so the tax can be a little higher."],
   ["Swaps","In a swap, also to a stablecoin, the law takes the higher of the value that you give and the value that you get. The page only has the value that you get, so the gain can be a little higher."],
   ["Which coins do I sell?","The oldest first (FIFO), over all your apps and wallets together."],
   ["Lowest tax","Selling all coins, the page can take first the coins with the smallest gain, or with a loss. Inside one coin the oldest always go first."],
   ["Losses","They take away gains. A loss that is left can take away up to 25% of interest and dividends, and then waits up to 4 years."],
   ["Buying again after a loss","The law says: if you buy again within a year what you sold at a loss, that loss counts later, when you sell again. It names no exception for crypto. The page warns, but does not move the loss."],
   ["When do I pay?","With the income tax return, April to June of the next year."],
   ["Modelo 721 (short version)","A report without tax, January to March. It is about crypto that a company keeps for you and that it does not have to report to Spain: more than €50,000 in total on 31 December. Coins in your own wallet do not count. There are exceptions."]])))+
  '<div class="note">An estimate for a tax resident of Spain, not for the Basque Country or Navarre. It counts only BTC, ETH, LINK, HYPE and SOL from your files, and it needs your files from the first purchase. Gains on dollars or stablecoins that you change later are not counted. Checked on 1 January 2027 in the law (BOE) and on Tax Agency pages: the rates, oldest coins first, swaps, costs and fees, the losses rules, and coins in your own wallet outside Modelo 721. Not checked there: the 50,000 euro limit, and how staking, other rewards and a fee paid in a coin are taxed. This is not tax advice: ask a tax adviser before a large sale.</div>';
}
if(globalThis.document?.addEventListener){
 // Typing and the slider change only the result: a new page would close the keyboard or stop the finger.
 document.addEventListener("input",e=>{
  const k=e.target.dataset?.tax;if(!k)return;const s=taxState(ui),now=Date.now();
  if(k==="pct"){s.pct=Number(e.target.value);s.qty="";const p=el("taxpct"),q=document.querySelector('[data-tax="qty"]'),b=taxBase(ui,now);if(p)p.textContent=s.pct+"%";if(q&&!b.why)q.value=shortCoin(b.held[taxCoin(b,s)]*s.pct/100);}
  else s[k]=e.target.value;
  if(k==="price"&&el("taxlive"))el("taxlive").hidden=false;
  const out=el("taxout");if(out)out.innerHTML=taxResult(ui,now);
 });
 document.addEventListener("click",e=>{
  const d=e.target.closest("button")?.dataset;if(!d)return;const s=()=>taxState(ui);
  if(d.taxcoin)Object.assign(s(),{coin:d.taxcoin,qty:"",price:""});else if(d.taxmode)s().mode=d.taxmode;else if(d.taxway)s().way=d.taxway;
  else if(d.taxpct)Object.assign(s(),{pct:Number(d.taxpct),qty:""});else if(d.taxlive)s().price="";else return;
  // What was typed is only on the screen: "shown" is cleared, so the page is always drawn again.
  document.activeElement?.blur?.();shown="";draw();
 });
 // Each time the page opens, it starts from the holdings and prices of now.
 window.addEventListener("hashchange",()=>{if(route(location.hash).page!=="tax")return;Object.assign(taxState(ui),{qty:"",price:""});draw();loadPrices();});
 draw();
}
