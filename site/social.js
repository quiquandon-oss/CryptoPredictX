"use strict";
// The Social page: the CryptoPredict X video kit for Google Flow (QUI-134). It is ready to copy: a branding prompt for
// Gemini (once), one prompt for a 14-second clip, one for the 6-second extension, and the post text. Monday, Wednesday
// and Friday: the model's range for the next 24 hours, the news of the last 48 hours, the events of the next 48 hours.
// Sunday: the week. It calls no AI service and sends nothing: the owner copies the texts.

const SOCIAL_PARTS=[[0,5,"Bitcoin range"],[5,9,"Main news"],[9,14,"Coming events"],[14,20,"Chainlink"]],SOCIAL_SECONDS=20,SOCIAL_WORDS=50;
const SOCIAL_STUDY="For study only. Not financial advice.";
const SOCIAL_FLOW="https://labs.google/fx/tools/flow";
const SOCIAL_SKIP=new Set("a an and are as at be bitcoin btc but by chainlink crypto day for from has hours important in is it its link major market markets more new news no of on or price prices than the this to with".split(" "));
const socialWords=t=>new Set(String(t).toLowerCase().replace(/[^a-z0-9 ]+/g," ").split(" ").map(w=>w.length>3?w.replace(/s$/,""):w).filter(w=>w&&!SOCIAL_SKIP.has(w)));
const socialNothing=t=>/^no\b|\bno (important|material|major|significant)\b/i.test(t);
const socialEnd=t=>t.replace(/[\s.;:,]+$/,"")+".";
const socialWeekday=t=>fmt(t,{weekday:"long"});
// Sunday is the recap of the week, every other day the update. The owner can change it on the page.
const socialKind=(ui,now)=>ui.socialKind||(new Date(now).getDay()===0?"week":"update");
// The days of older data that each video needs besides the newest.
const socialBack=kind=>kind==="week"?[1,2,3,4,5,6]:[1];
// Videos are planned on Monday, Wednesday, Friday (update) and Sunday (week). The other days are only made by hand.
const socialPlanned=now=>[0,1,3,5].includes(new Date(now).getDay());

// An older data file counts only if it was really made near the time that it stands for.
const socialAt=(d,t)=>{const made=utcMs(d?.generated_at);return made>=t-4*3600000&&made<=t+2*3600000;};
// The news recaps of one data file that were posted inside the window.
const socialRows=(d,now,span)=>(d?.news?.rows??[]).filter(r=>{const t=utcMs(r?.recap?.posted_at);return r?.status==="ok"&&r.recap?.status==="ok"&&t<=now+SKEW_MS&&t>=now-span;});
// The news are complete only when every older file was read and every 24 hours of the window has a recap.
function socialWindow(d,past,kind,now){
 const days=kind==="week"?7:2,list=[d],gaps=new Set();
 for(const back of socialBack(kind)){const x=past.find(y=>socialAt(y,now-back*86400000));if(x)list.push(x);else gaps.add(back);}
 const posted=list.flatMap(x=>socialRows(x,now,days*86400000)).map(r=>utcMs(r.recap.posted_at));
 for(let k=0;k<days;k++)if(!posted.some(t=>t<=now-k*86400000+SKEW_MS&&t>now-(k+1)*86400000))gaps.add(k);
 return{list,span:days*86400000,missing:gaps.size};
}

// The news of all the data files of the window. The same story of several writers is one line, ranked by writers, then by
// how much it moves the market in their view.
function socialStories(list,now,span){
 const stories=[],seen=new Set();
 for(const d of list)for(const r of socialRows(d,now,span)){
  const parts=[...Object.entries(r.recap.sections??{}),["LINK",r.recap.coins?.LINK]];
  for(const[part,v]of parts){
   const title=v?.title||v?.facts?.[0],coin=part==="LINK";
   const id=coin+" "+r.source+" "+title;
   if(!title||socialNothing(title)||seen.has(id))continue;seen.add(id); // the same recap in two data files
   const link=(v.links??[]).find(x=>/^https:\/\/[^\s<>"']+$/.test(x)),x={source:r.source,title,link,weight:finite(v.weight)?v.weight:0,impact:finite(v.score)?Math.abs(v.score):0,words:socialWords(title)};
   const same=stories.find(s=>s.coin===coin&&!s.all.some(y=>y.source===x.source)&&s.all.some(y=>y.title===title||[...x.words].filter(w=>y.words.has(w)).length>=3));
   if(same)same.all.push(x);else stories.push({coin,all:[x]});
  }
 }
 const rank=s=>s.all.length*10000+Math.max(...s.all.map(y=>y.impact*1000+y.weight));
 // Without a link the owner cannot check a story: it is not offered.
 return stories.filter(s=>s.all.some(y=>y.link)).sort((a,b)=>rank(b)-rank(a)).map(s=>{
  const title=s.all.map(y=>y.title).sort((a,b)=>a.length-b.length)[0];
  return{key:title,title,coin:s.coin,writers:s.all.length,all:s.all};
 });
}

// Events still ahead: from the news AIs, from Muse and the US rate decisions. The most important first, then the soonest.
// Two events are the same only by name and time, or when both name the same US rate decision.
const socialFed=name=>/\b(fed|fomc|federal reserve|interest)\b.*\bdecision\b/i.test(name);
function socialEvents(list,ui,now,ahead){
 const out=[],seen=new Set();
 const add=(t,name,rank)=>{const id=t+String(name).toLowerCase().replace(/[^a-z0-9]/g,"");
  if(!(t>now&&t<=now+ahead)||!name||seen.has(id)||(socialFed(name)&&out.some(e=>socialFed(e.name)&&Math.abs(e.t-t)<=3600000)))return;seen.add(id);out.push({t,name,rank,key:t+" "+name});};
 for(const t of FED.map(utcMs))add(t,"US interest rate decision",3);
 for(const d of list){
  for(const r of d?.news?.rows??[])if(r?.status==="ok")for(const e of r.recap?.events??[])add(utcMs(e?.time_utc),e?.name,e?.importance);
 }
 for(const e of museEvents(newestMuse(list[0],ui.muse),now))add(e.t,e.name,e.level===LEVELS[3]?3:e.level===LEVELS[2]?2:1);
 return out.sort((a,b)=>b.rank-a.rank||a.t-b.t);
}

// The 8 in 10 range of the main model for the next 24 hours, only from a fresh forecast. Rounded outward, so it never
// sounds narrower than it is.
function socialRange(d,coin,now,step,digits){
 const l=asset(d,coin)?.forecasts?.latest,f=l&&fresh(l.origin_utc,now)?l.models?.chronos?.["24h"]:null;
 if(!good(f)||!finite(l.price))return null;
 return{at:utcMs(l.origin_utc),price:l.price,low:usd(Math.floor(f.prices[0]/step)*step,digits),high:usd(Math.ceil(f.prices[8]/step)*step,digits)};
}
// The week that ended and the range of the next 7 days, made from the daily closes (the Monte Carlo of the Overview).
function socialWeek(ui,coin,now,step,digits){
 const w=ui.week?.[coin];
 if(!w||w.day!==Math.floor(now/86400000)-1)return null;
 return{price:w.close,change:socialMove(w.change),low:usd(Math.floor(w.low/step)*step,digits),high:usd(Math.ceil(w.high/step)*step,digits)};
}
const socialMove=v=>Math.abs(v)<.05?"flat":(v>0?"up ":"down ")+Math.abs(v).toFixed(1)+"%";

// Flow refuses a video that names a well-known person, so the function is said, not the name. The functions are those of
// January 2027: check this list after an election or a change of job. A person who is not in it is "A key voice".
const SOCIAL_FUNCTIONS=[
 [/\b(?:(?:US )?President )?(?:Donald (?:J\. )?)?Trump\b(?! Media)/g,"the US President"],
 [/\b(?:Vice President )?(?:JD |J\.D\. )?Vance\b/g,"the US Vice President"],
 [/\b(?:Treasury Secretary )?(?:Scott )?Bessent\b/g,"the US Treasury Secretary"],
 [/\b(?:(?:Fed|Federal Reserve) Chair(?:man)? )?(?:Kevin )?Warsh\b/g,"the Federal Reserve chair"],
 [/\b(?:(?:Fed|Federal Reserve) Chair(?:man)? )?(?:Jerome |Jay )?Powell\b/g,"the former Federal Reserve chair"],
 [/\b(?:SEC Chair(?:man)? )?(?:Paul )?Atkins\b/g,"the SEC chair"],
 [/\b(?:ECB President )?(?:Christine )?Lagarde\b/g,"the European Central Bank president"],
 [/(?:\b[Tt]he )?\b(?:President )?(?:Xi Jinping|Xi)\b/g,"China's President"],
 [/(?:\b[Tt]he )?\b(?:President )?(?:Vladimir )?Putin\b/g,"Russia's President"],
 [/\b(?:Elon )?Musk\b/g,"the Tesla chief"],
 [/\b(?:Michael )?Saylor\b/g,"the Strategy chairman"],
 [/\b(?:Larry )?Fink\b/g,"the BlackRock chief"],
 [/\b(?:Vitalik )?Buterin\b|\bVitalik\b/g,"the Ethereum co-founder"]];
const socialNoNames=text=>SOCIAL_FUNCTIONS.reduce((t,[name,role])=>t.replace(name,(m,...a)=>{
 const before=t.slice(0,a.at(-2)),bare=before.replace(/\b[Tt]he $/,""),r=bare===before?role:role.replace(/^the /,before.slice(bare.length));
 return/(^|[.!?:] )$/.test(before)?r[0].toUpperCase()+r.slice(1):r;}),String(text));
// An important voice is said by function. A name that is not in the list is not said at all.
const socialWho=who=>{const role=socialNoNames(who.trim());return role===who.trim()?"A key voice":role;};

// Important voices (found by Muse) of the last 48 hours: decisions first, then the newest. A short sentence is said as
// it is written. A long one is not cut, because a cut quote can change its meaning: only who spoke, and about what.
function socialVoices(d,ui,now){
 const rows=newestMuse(d,ui.muse).muse.voices?.rows;
 return(Array.isArray(rows)?rows:[]).filter(v=>v&&utcMs(v.said_utc)<=now&&now-utcMs(v.said_utc)<=2*86400000&&typeof v.who==="string"&&typeof v.text==="string"&&Object.hasOwn(TOPIC,v.topic)&&safeUrl(v.url))
  .sort((a,b)=>(b.words_or_decision==="decision")-(a.words_or_decision==="decision")||utcMs(b.said_utc)-utcMs(a.said_utc))
  .map(v=>{const who=socialWho(v.who),full=who+": "+socialNoNames(v.text.trim());return{key:v.said_utc+" "+v.who,who:v.who,text:v.text,url:v.url,says:full.split(/\s+/).length<=14,line:full.split(/\s+/).length<=14?socialEnd(full):who+" spoke on "+TOPIC[v.topic].toLowerCase()+"."};});
}
// Foufi's newest video, if it is from the last 2 days (the week: 8 days). Only the direction is said, in fixed words and
// without the name (the owner's decision):
// it is the opinion of one person, summed up by an AI.
function socialFoufi(ui,now,week){
 const x=ui.foufi,of=(week?["week","morning","evening"]:["morning","evening"]).map(k=>x?.[k]).filter(v=>v&&v.at<=now+SKEW_MS&&now-v.at<=(week?8:2)*86400000&&finite(v.score)).sort((a,b)=>b.at-a.at);
 const v=week&&x?.week&&of.includes(x.week)?x.week:of[0];
 return v?[{key:String(v.at),at:v.at,reason:v.reason,line:v.score>0?"Separately, one analyst is positive on Bitcoin.":v.score<0?"Separately, one analyst is negative on Bitcoin.":"Separately, one analyst sees no clear direction for Bitcoin."}]:[];
}
// What was read to make this proposal, so that a missing source is seen.
function socialSources(d,ui,voices,foufi){
 const rows=d?.news?.rows??[],names={chatgpt:"ChatGPT",grok:"Grok",gemini:"Gemini"};
 return[...rows.map(r=>(names[r.source]??r.source)+(r.status==="ok"?" ✓":" (old or missing today)")),
  "Important voices "+(voices.length?"✓ "+voices.length:ui.muse?"(none in 48 hours)":"(not read yet)"),
  "Foufi "+(foufi.length?"✓":ui.foufi===undefined?"(not read yet)":"(no recent video)")].join(" · ");
}

// The choice of the owner if it is still there, else the first one. "none" leaves it out.
const socialPicked=(list,key)=>key==="none"?null:list.find(x=>x.key===key)??list[0]??null;

function socialKit(d,now,ui={}){
 const kind=socialKind(ui,now),week=kind==="week",range=week?(c,s,n)=>socialWeek(ui,c,now,s,n):(c,s,n)=>socialRange(d,c,now,s,n);
 const btc=range("BTC",100,0),link=range("LINK",.01,2);
 if(!btc||!link)return null;
 const{list,span,missing}=socialWindow(d,ui.past?.list??[],kind,now);
 const stories=socialStories(list,now,span),news=stories.filter(s=>!s.coin),linkNews=stories.filter(s=>s.coin),events=socialEvents(list,ui,now,(week?7:2)*86400000);
 const voices=socialVoices(d,ui,now),views=socialFoufi(ui,now,week);
 const picked=ui.socialPick??{},view=socialPicked(views,picked.foufi),main=socialPicked(news,picked.news),own=socialPicked(linkNews,picked.link),next=socialPicked(events,picked.event);
 // The third scene has one subject: the coming event, or an important voice when there is no event.
 const voice=picked.voice?socialPicked(voices,picked.voice):voices.find(v=>v.says)??null,third=next?"event":voice?"voice":"";
 const since=week?"this week":"in the last 48 hours";
 // "None" is said only when there is none. A choice that is left out, or news that are not complete, claim nothing.
 const quiet="Forecasts are a study, not a promise.";
 const script=[
  week?"Bitcoin this week: "+btc.change+". Next 7 days: "+btc.low+" to "+btc.high+".":"Bitcoin, next 24 hours: "+btc.low+" to "+btc.high+".",
  main?(week?"Main news: ":"News: ")+socialEnd(main.title):!news.length&&!missing?"No major news "+since+".":quiet,
  [next?(week?"Next week: ":"Coming up: ")+next.name.replace(/[\s.;:,]+$/,"")+", "+socialWeekday(next.t)+".":voice?voice.line:view?"":!events.length?"No big event listed yet.":quiet,view?view.line:""].filter(Boolean).join(" "),
  [week?"Chainlink: "+link.change+" this week, "+link.low+" to "+link.high+" next.":"Chainlink: "+link.low+" to "+link.high+".",own?socialEnd(own.title):"","Study only, not financial advice."].filter(Boolean).join(" ")];
 script.forEach((t,i)=>{script[i]=socialNoNames(t);});
 const label=week?"RANGE FROM PAST MOVES, NOT A FORECAST":"TEST FORECAST, NEXT 24 HOURS, 8 IN 10";
 return{kind,at:week?now:btc.at,news,linkNews,events,main,own,next,voices,views,voice,view,third,sources:socialSources(d,ui,voices,views),missing,script,label,
  big:{btc:"BTC "+btc.low+" – "+btc.high,link:"LINK "+link.low+" – "+link.high},
  post:"CryptoPredict X: "+(week?"the week in Bitcoin and Chainlink":"Bitcoin and Chainlink, what comes next")+", "+date(now)+". "+SOCIAL_STUDY+" #CryptoPredictX #bitcoin #btc #chainlink #crypto"};
}

// The same brand words go into every prompt, so all the videos look alike even without the branding files.
const SOCIAL_BRAND=["BRAND: CryptoPredict X",
 "- Dark navy background (#081428), accents cyan (#22d9f5) and violet (#b9a5ff), green (#2ee68a) for up, red (#ff6f87) for down.",
 "- The name \"CryptoPredict X\" at the top for the whole video, with the X in a cyan to violet gradient.",
 "- Small line at the bottom of the title area, for the whole video: \"FOR STUDY ONLY · NOT FINANCIAL ADVICE\".",
 "- Large bold white sans-serif text with high contrast. Keep the top 10%, the bottom 20% and the right edge free.",
 "- One calm, clear news voice in English. Soft electronic music, quieter than the voice. No people, no other logos."].join("\n");

// For Gemini, once: the branding files that Flow can then use as references.
const SOCIAL_BRANDING=["You are the brand designer of \"CryptoPredict X\", an app that studies crypto forecasts. I attach its logo. Keep the logo exactly as it is: do not redraw it.",
 SOCIAL_BRAND,
 "Make these for vertical videos (9:16, 1080x1920):\n1. A brand board image: the logo, the name, the colors with their codes, the text style and where each text goes.\n2. A background image with no text, in the brand style, that I can use as a reference in Google Flow.\n3. An end card image: the logo, \"CryptoPredict X\" and \"For study only. Not financial advice.\"\n4. A short brand description, at most 80 words, that I can paste into a video prompt.",
 "RULES\nEvery item must say or respect this: the content is for study only and is not financial advice. No promise of gain, no \"buy\" or \"sell\", no rocket or money pictures, no guarantee that a forecast is right."].join("\n\n");

const SOCIAL_PICTURES=[
 "A golden coin with the Bitcoin symbol turns slowly above a dark trading desk, and a soft band of light shows a price range.",
 "A digital globe with streams of light turns, like a modern news studio.",
 "A glowing calendar made of light turns its page.",
 "A blue hexagon linked to a network of glowing nodes pulses gently, then the end card with the CryptoPredict X logo."];
function socialScene(kit,texts,i){
 const screen=[
  'Big in the middle: "'+kit.big.btc+'". Small under it: "'+kit.label+'"',
  'Label: "MAIN NEWS"',
  'Label: "'+(kit.third==="voice"?"IMPORTANT VOICE":kit.third==="event"?"COMING UP":"WHAT TO WATCH")+'"',
  'Big in the middle: "'+kit.big.link+'". Small under it: "'+kit.label+'". End card: "'+SOCIAL_STUDY+'"'][i];
 return"Scene "+(i+1)+", "+SOCIAL_PARTS[i][0]+" to "+SOCIAL_PARTS[i][1]+" seconds\nPicture: "+(i===2&&kit.third!=="event"?"Soft beams of light cross a calm studio with a microphone made of light.":SOCIAL_PICTURES[i])+"\nOn screen: "+screen+"\nVOICE: \""+String(texts[i]).trim()+"\"";
}
const SOCIAL_RULES="RULES\nWrite and say every number and word exactly as given. Add no other number, text, price, forecast or advice.";
// Flow makes at most 15 seconds at once: a 14-second clip, then an extension of 6 seconds.
const socialPrompt1=(kit,texts)=>["Make a 14-second vertical video (9:16), the first part of a 20-second "+(kit.kind==="week"?"weekly recap":"update")+" about Bitcoin and Chainlink.",SOCIAL_BRAND,...[0,1,2].map(i=>socialScene(kit,texts,i)),SOCIAL_RULES,"Use the image cpx-intro as the opening frame and keep its logo, name and colors unchanged. Show it for half a second at most, then go straight to scene 1: the voice starts at once."].join("\n\n");
const socialPrompt2=(kit,texts)=>["Extend this video by 6 seconds. Same style, same voice, same music, no cut in the look. Times below are times of the whole video.",SOCIAL_BRAND,socialScene(kit,texts,3),SOCIAL_RULES,"End on the image cpx-intro, unchanged."].join("\n\n");

// Before the prompts: the whole text is read as one, by the owner and, if wanted, by Gemini. What a program can see
// is listed; whether the text means something is the owner's answer.
function socialDoubts(said){
 const all=said.join(" "),out=[];
 if(/ spoke on /.test(all))out.push("A line says who spoke, but not what they said.");
 if(/\bA key voice\b/.test(all))out.push("A line does not say who the voice is.");
 if(said.some(t=>/(\.\.\.|…)/.test(t)||!/[.!?]["”')]?$/.test(t.trim())))out.push("A line looks cut.");
 if(socialCount(said)>SOCIAL_WORDS)out.push("The text is too long for "+SOCIAL_SECONDS+" seconds.");
 return out;
}
// Muse reviews and improves the text. The app cannot call Muse: the owner copies the request, and pastes the answer back.
const socialCheck=said=>["Review the voice text of a "+SOCIAL_SECONDS+"-second video, as a viewer who knows nothing about it. Then improve it: each sentence must mean something, and the four parts must read as one clear story.",
 "Rules: keep every number exactly as it is, in the same part. Add no new fact, number or name of a person. Give no advice. At most "+SOCIAL_WORDS+" words in total. Part 4 must end with \"Study only, not financial advice.\"",
 "Answer with exactly four lines, and nothing else, in this form:\n1: ...\n2: ...\n3: ...\n4: ...",
 said.map((t,i)=>(i+1)+": "+t).join("\n")].join("\n\n");
// The four lines of the answer, each one checked: a line that changes a number or drops the warning is not used.
function socialAnswer(answer,said){
 const got={};
 for(const line of String(answer).split("\n")){const m=/^[\s*>]*([1-4])\s*[:.)\]]\**\s*(.*\S)/.exec(line);if(m)got[m[1]-1]=m[2].replace(/^["“*]+|["”*]+$/g,"");}
 if(Object.keys(got).length!==4)return{lines:null,note:"The answer does not have the four lines 1: to 4:. Nothing was changed."};
 const numbers=t=>(t.match(/\d+(?:[.,]\d+)*/g)??[]).sort().join(" "),refused=[];
 const lines=said.map((old,i)=>{
  const t=socialNoNames(got[i].trim());
  if(numbers(t)!==numbers(old)||/foufi/i.test(t)||(i===3&&!/study only, not financial advice\.?$/i.test(t))){refused.push(i+1);return old;}
  return t;});
 return{lines,note:refused.length?"Not used, because a number or the warning changed: line "+refused.join(", ")+". Read the text again.":"Muse's words are in. Read the text again."};
}

// Captions: one for each sentence, inside the time of its part, longer sentences shown longer.
const socialTime=s=>"00:00:"+String(Math.floor(s)).padStart(2,"0")+","+String(Math.round(s%1*1000)).padStart(3,"0");
function socialSrt(script){
 const out=[];
 script.forEach((text,i)=>{
  const[from,to]=SOCIAL_PARTS[i],lines=String(text).split(/(?<=[.!?])\s+/).map(x=>x.trim()).filter(Boolean),total=lines.join("").length;
  let done=0;
  for(const line of lines){const a=from+(to-from)*done/total;done+=line.length;out.push((out.length+1)+"\n"+socialTime(a)+" --> "+socialTime(from+(to-from)*done/total)+"\n"+line);}
 });
 return out.join("\n\n")+"\n";
}

// The owner's own words replace the made ones. When the data changes, they are no longer used: they can hold old numbers.
// The page still shows them.
function socialTexts(kit,ui){
 return kit.script.map((made,i)=>{const e=ui.social?.[kit.kind+i];const old=e&&e.from!==made?e.text:null;return{text:e&&old===null?e.text:made,old};});
}
const socialCount=texts=>texts.join(" ").split(/\s+/).filter(Boolean).length;
const socialButton=(what,label)=>'<button class="up2" data-social="'+what+'">'+label+'</button>';
const socialOpen=(href,label,more="")=>'<a href="'+href+'" target="_blank" rel="noopener noreferrer" class="up2" style="text-decoration:none"'+more+'>'+label+'</a>';
const socialBox=(id,text)=>'<details class="info"><summary>Read it</summary><div class="ex" id="'+id+'" style="white-space:pre-wrap">'+esc(text)+'</div></details>';
const socialCopy=(title,what,text)=>'<div class="vo"><b>'+title+'</b>'+socialButton(what,"Copy")+socialBox("social"+what,text)+'</div>';
// One choice: the list with the chosen one marked, and "none".
function socialChoice(name,title,list,chosen,line){
 const option=(value,on,html)=>'<label class="p" style="display:block;margin:8px 0"><input type="radio" name="social'+name+'" data-social="'+name+'" value="'+esc(value)+'"'+(on?" checked":"")+'> '+html+'</label>';
 return'<div class="vo"><b>'+title+'</b>'+(list.length?"":'<p class="s">Nothing found.</p>')+list.slice(0,5).map(x=>option(x.key,chosen===x,line(x))).join("")+option("none",!chosen,"Leave it out")+'</div>';
}
const socialStoryLine=s=>esc(s.title)+' <span class="s">('+(s.writers>1?s.writers+" writers":esc(s.all[0].source))+')</span> <a class="s" style="color:var(--cyan)" href="'+esc(s.all.find(y=>y.link).link)+'" target="_blank" rel="noopener noreferrer">check ↗</a>';
const socialEventLine=e=>esc(e.name)+' <span class="s">('+socialWeekday(e.t)+" "+clock(e.t)+')</span>';

function socialPage(d,ui,now){
 const kind=socialKind(ui,now),kit=socialKit(d,now,ui);
 const head=card('<div class="k">CryptoPredict X · '+SOCIAL_SECONDS+'-second video</div><h2>'+(kind==="week"?"The week":"Next 48 hours")+'</h2><p class="s">Monday, Wednesday, Friday: the update. Sunday: the week.</p>'+(socialPlanned(now)?"":'<p class="s w">No video is planned today. You can still make one.</p>')+''+tabs({update:"Update",week:"Week"},kind,"data-social-kind"));
 const brand=card('<div class="k"><strong>Brand, only once</strong></div><p class="s">Save the logo, open Gemini, attach the logo and paste the prompt. Put the intro image that it makes in your Flow project and name it cpx-intro.</p>'+
  socialOpen("icons/icon-512.png","Save the logo",' download="cryptopredictx-logo.png"')+socialButton("branding","Copy the branding prompt")+socialOpen("https://gemini.google.com/app","Open Gemini ↗")+socialBox("socialbranding",SOCIAL_BRANDING));
 if(!kit)return head+card('<h2>No video now</h2><p class="p">'+(kind==="week"?"The daily prices for the week are not read yet. Wait a few seconds. If this stays, try again later.":"The Bitcoin or Chainlink forecast is old or not complete. A video with old numbers must not go out. Try again after the next update.")+'</p>',"down")+brand;
 const texts=socialTexts(kit,ui),said=texts.map(t=>t.text),words=socialCount(said);
 const doubts=socialDoubts(said),ok=ui.socialOk===said.join("\n");
 if(kit.missing)return head+card('<h2>News not complete</h2><p class="p">'+kit.missing+' day'+(kit.missing>1?"s":"")+' of news could not be read. A video must not go out with a part of the news. The app tries again by itself.</p>',"warn")+brand;
 return head+
  card('<div class="k"><strong>The proposed video</strong></div><p class="s">'+esc(kit.sources)+'</p>'+
   said.map((t,i)=>'<div class="vo"><b>'+SOCIAL_PARTS[i][0]+'–'+SOCIAL_PARTS[i][1]+' s</b><p class="p">'+esc(t)+'</p></div>').join("")+'<p class="s">Change a choice below and the video changes.</p>')+
  card('<div class="k"><strong>1. Check the choices</strong></div><p class="s">Already chosen for you. Open "check" before you post.</p>'+
   socialChoice("news","Main news",kit.news,kit.main,socialStoryLine)+socialChoice("event","Coming event",kit.events,kit.next,socialEventLine)+socialChoice("voice","Important voice (said when no event is chosen)",kit.voices,kit.voice,v=>esc(v.who)+": "+esc(v.text)+' <a class="s" style="color:var(--cyan)" href="'+esc(v.url)+'" target="_blank" rel="noopener noreferrer">check ↗</a>')+
   socialChoice("foufi","Foufi",kit.views,kit.view,f=>esc(f.line)+(f.reason?' <span class="s">'+esc(f.reason)+'</span>':""))+
   socialChoice("link","Chainlink news",kit.linkNews,kit.own,socialStoryLine))+
  card('<div class="k"><strong>2. Does the text make sense?</strong></div><p class="p">'+esc(said.join(" "))+'</p>'+doubts.map(x=>'<p class="s w">'+x+'</p>').join("")+socialButton("check","Muse check: copy the request")+
   '<label class="s" style="display:block;margin-top:10px">Paste Muse\'s answer<textarea data-social="paste" rows="4">'+esc(ui.musePaste??"")+'</textarea></label>'+socialButton("muse","Use Muse\'s words")+(ui.museNote?'<p class="s w">'+esc(ui.museNote)+'</p>':"")+
   '<label class="p" style="display:block;margin:10px 0"><input type="checkbox" data-social="ok"'+(ok?" checked":"")+'> I read the whole text and it makes sense</label>',doubts.length?"warn":"")+
  card('<div class="k"><strong>3. Make it in Flow</strong></div>'+(ok?"":'<p class="s w">Tick step 2 to get the prompts.</p>')+'<p class="p">Open Flow and set <b>9:16</b> and <b>720p</b>. In your CryptoPredict X project, add the image <b>cpx-intro</b> before each paste.</p>'+socialOpen(SOCIAL_FLOW,"Open Flow ↗")+
   (ok?socialCopy("A. Paste, length 14 s, generate","prompt1",socialPrompt1(kit,said))+
   socialCopy("B. Press Extend, length 6 s, paste","prompt2",socialPrompt2(kit,said)):"")+
   '<p class="s">Then download the video. About 72 Flow credits at 720p.</p>')+
  card('<div class="k"><strong>4. Post on TikTok</strong></div><p class="p">'+esc(kit.post)+'</p>'+socialButton("post","Copy the post text")+socialOpen("https://www.tiktok.com/upload","Open TikTok upload ↗")+
   '<div class="qr"><b>Before posting</b><span>Check every number and the name. Turn on the “AI-generated content” label. No buy or sell words, no paid promotion.</span></div>')+
  card('<details class="info"><summary>Change the words, or get captions</summary><p class="s" id="socialn">'+words+' words. About '+SOCIAL_WORDS+' fit in '+SOCIAL_SECONDS+' seconds.</p>'+
   texts.map((t,i)=>'<label class="s">'+SOCIAL_PARTS[i][0]+'–'+SOCIAL_PARTS[i][1]+' s · '+SOCIAL_PARTS[i][2]+'<textarea data-social="text'+i+'" rows="3">'+esc(t.text)+'</textarea></label>'+(t.old===null?"":'<p class="s w">The data changed, so your edit is not used. It was: “'+esc(t.old)+'”</p>')).join("")+
   socialButton("script","Copy the script")+socialButton("srt","Copy the captions (SRT)")+'</details>'+(words>SOCIAL_WORDS?'<p class="s w">'+words+' words: too long for '+SOCIAL_SECONDS+' seconds. Shorten the news or the event.</p>':""))+
  brand;
}

if(globalThis.document?.addEventListener){
 const put=async(button,text)=>{
  const label=button.textContent;
  try{await navigator.clipboard.writeText(text);button.textContent="Copied ✓";}catch(e){button.textContent="Copy did not work";}
  setTimeout(()=>{button.textContent=label;},2000);
 };
 globalThis.loadSocial?.(); // opened directly on this page
 document.addEventListener("input",e=>{
  const what=e.target?.dataset?.social;
  if(what==="paste"){ui.musePaste=e.target.value;return;} // kept when the page is drawn again
  if(e.target?.tagName!=="TEXTAREA"||!what?.startsWith("text"))return;
  const kit=socialKit(data,Date.now(),ui);if(!kit)return;
  const i=Number(what.slice(4));ui.social??={};ui.social[kit.kind+i]={from:kit.script[i],text:e.target.value};
  const said=socialTexts(kit,ui).map(t=>t.text);
  for(const[id,text]of[["socialprompt1",socialPrompt1(kit,said)],["socialprompt2",socialPrompt2(kit,said)]]){const q=document.getElementById(id);if(q)q.textContent=text;}
  const n=document.getElementById("socialn");if(n)n.textContent=socialCount(said)+" words. About "+SOCIAL_WORDS+" fit in "+SOCIAL_SECONDS+" seconds.";
 });
 document.addEventListener("change",e=>{
  const what=e.target?.dataset?.social;
  if(what==="ok"){const kit=socialKit(data,Date.now(),ui);ui.socialOk=e.target.checked&&kit?socialTexts(kit,ui).map(t=>t.text).join("\n"):"";draw();return;}if(!["news","event","link","voice","foufi"].includes(what))return;
  ui.socialPick??={};ui.socialPick[what]=e.target.value;draw();
 });
 document.addEventListener("click",e=>{
  const kind=e.target?.closest?.("button[data-social-kind]");
  if(kind){ui.socialKind=kind.dataset.socialKind;ui.socialPick={};draw();loadSocial();return;}
  const button=e.target?.closest?.("button[data-social]");if(!button)return;
  const what=button.dataset.social;
  if(what==="branding"){put(button,SOCIAL_BRANDING);return;}
  const kit=socialKit(data,Date.now(),ui);
  if(!kit||kit.missing){draw();return;} // the numbers or the news became old while the page was open
  const said=socialTexts(kit,ui).map(t=>t.text);
  if(what==="muse"){
   const{lines,note}=socialAnswer(ui.musePaste??"",said);ui.museNote=note;
   if(lines){ui.social??={};lines.forEach((t,i)=>{if(t!==said[i])ui.social[kit.kind+i]={from:kit.script[i],text:t};});ui.musePaste="";}
   draw();return;
  }
  // The prompts only for the exact text that was read: a change of a word or of the data asks for a new reading.
  if((what==="prompt1"||what==="prompt2")&&ui.socialOk!==said.join("\n")){draw();return;}
  put(button,what==="check"?socialCheck(said):what==="script"?said.join("\n\n"):what==="srt"?socialSrt(said):what==="post"?kit.post:what==="prompt1"?socialPrompt1(kit,said):socialPrompt2(kit,said));
 });
}
