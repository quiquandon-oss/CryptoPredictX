"""The Social page: the video kit for Google Flow. It never says old numbers and always says it is not advice."""
from pathlib import Path

from tests.test_site_contract import HTML, node

SITE = Path(__file__).resolve().parents[1] / "site"
DATA = r"""
const cone=(price)=>({call:"NEUTRAL",probs:[.3,.3,.4],move_pct:.1,prices:[.97,.98,.985,.99,1,1.01,1.015,1.02,1.03].map(x=>price*x)});
const forecast=(price)=>({latest:{origin_utc:"2026-12-24T15:00:00Z",price,models:{chronos:{"24h":cone(price)}}}});
const item=(title,links=["https://example.com/a"],weight=25)=>({title,links,weight});
const ago=h=>new Date(now-h*3600000).toISOString().slice(0,19)+"Z";
const writer=(source,macro,link,events=[],hours=2)=>({source,status:"ok",recap:{status:"ok",posted_at:ago(hours),sections:{macro:item(macro)},coins:{LINK:item(link)},events}});
const later=h=>new Date(now+h*3600000).toISOString().slice(0,19)+"Z";
const daily=()=>{const d=make();d.generated_at=ago(0);d.page.forecasts=forecast(49120);d.page.more={LINK:{forecasts:forecast(7.34)}};d.muse=undefined;
 d.news={rows:[writer("chatgpt","Fed minutes signal more rate rises","No important LINK news",[{time_utc:later(20),name:"US jobs report",importance:3},{time_utc:later(100),name:"Far event",importance:3}]),
  writer("grok","Fed minutes show more rate hikes likely","No major LINK news",[{time_utc:later(5),name:"Small speech",importance:1}])]};return d;};
const snap=(k,rows)=>({generated_at:ago(24*k),news:{rows}});
const old=()=>({past:{list:[snap(1,[writer("grok","Exchange hack hits record","Chainlink signs a large bank",[{time_utc:later(30),name:"Options expiry",importance:2}],26)])]}});
const week=()=>({past:{list:[1,2,3,4,5,6].map(k=>snap(k,[writer("grok","Story of day "+k,"No material news",[],24*k+2)]))}});
"""


def test_the_update_says_the_ranges_the_news_of_48_hours_and_the_next_events():
    node(DATA + r"""
const ui={socialKind:"update",...old()},k=socialKit(daily(),now,ui);
assert.equal(k.script[0],"Bitcoin, next 24 hours: $47,600 to $50,600.");
assert.equal(k.script[1],"News: Fed minutes signal more rate rises.");
assert.equal(k.script[2],"Coming up: US jobs report, Friday.");
assert.equal(k.script[3],"Chainlink: $7.11 to $7.57. Chainlink signs a large bank. Study only, not financial advice.");
has(k.news.map(x=>x.title).join(),"Exchange hack");has(k.events.map(x=>x.name).join(),"Options expiry","Small speech");
not(k.events.map(x=>x.name).join(),"Far event");assert.equal(k.missing,0);
""")


def test_the_owner_can_change_or_leave_out_each_choice():
    node(DATA + r"""
const ui={socialKind:"update",socialPick:{news:"Exchange hack hits record",event:"none",link:"none"},...old()},k=socialKit(daily(),now,ui);
assert.equal(k.script[1],"News: Exchange hack hits record.");assert.equal(k.script[2],"Forecasts are a study, not a promise.");
assert.equal(k.script[3],"Chainlink: $7.11 to $7.57. Study only, not financial advice.");
const page=socialPage(daily(),ui,now);has(page,'value="none" checked',"check ↗");
""")


def test_the_prompts_carry_the_brand_the_numbers_and_the_warning():
    node(DATA + r"""
const k=socialKit(daily(),now,{socialKind:"update",...old()}),a=socialPrompt1(k,k.script),b=socialPrompt2(k,k.script);
has(a,"14-second","9:16","CryptoPredict X","NOT FINANCIAL ADVICE",'"BTC $47,600 – $50,600"',"TEST FORECAST","Scene 3, 9 to 14 seconds",k.script[0]);not(a,"Scene 4","undefined","NaN");
has(b,"Extend this video by 6 seconds","CryptoPredict X",'"LINK $7.11 – $7.57"',"For study only. Not financial advice.",k.script[3]);not(b,"undefined","NaN");
has(a,"Use the image cpx-intro as the opening frame");has(b,"End on the image cpx-intro, unchanged.");
has(SOCIAL_BRANDING,"CryptoPredict X","study only","not financial advice","logo");
has(k.post,"CryptoPredict X","For study only. Not financial advice.");
""")


def test_the_week_uses_the_daily_closes_and_is_the_default_on_sunday():
    node(DATA + r"""
const d0=Math.floor(now/86400000)-1,ui={socialKind:"week",...week(),week:{BTC:{day:d0,close:49000,change:2.14,low:45050,high:53020},LINK:{day:d0,close:7.3,change:-1.2,low:6.505,high:8.104}}};
const k=socialKit(daily(),now,ui);
assert.equal(k.script[0],"Bitcoin this week: up 2.1%. Next 7 days: $45,000 to $53,100.");
has(k.script[2],"Next week: ");has(k.script[3],"down 1.2% this week","$6.50 to $8.11","not financial advice");
has(socialPrompt1(k,k.script),"weekly recap","NOT A FORECAST");has(k.events.map(x=>x.name).join(),"Far event");assert.equal(k.missing,0);
assert.equal(socialKit(daily(),now,{socialKind:"week"}),null);
ui.week.BTC.day=d0-1;assert.equal(socialKit(daily(),now,ui),null);
assert.equal(socialKind({},Date.parse("2026-12-27T12:00:00Z")),"week");assert.equal(socialKind({},Date.parse("2026-12-28T12:00:00Z")),"update");
""")


def test_an_old_forecast_gives_no_video_but_the_branding_stays():
    node(DATA + r"""
const ui={socialKind:"update"};
assert.equal(socialKit(daily(),now+3*3600000,ui),null);
const page=socialPage(daily(),ui,now+3*3600000);has(page,"No video now","Copy the branding prompt");not(page,"prompt1");
const d=daily();delete d.page.more;assert.equal(socialKit(d,now,ui),null);
""")


def test_a_story_without_a_link_is_not_offered_and_text_is_escaped():
    node(DATA + r"""
const d=daily();d.news.rows=[writer("chatgpt","A <b>story</b>","No material news")];d.news.rows[0].recap.sections.macro.links=[];
assert.equal(socialKit(d,now,{socialKind:"update"}).news.length,0);
d.news.rows[0].recap.sections.macro.links=["https://example.com/a"];
const page=socialPage(d,{socialKind:"update",...old()},now);has(page,"A &lt;b&gt;story");not(page,"A <b>story");
""")


def test_the_captions_cover_20_seconds_and_an_edit_for_old_data_is_not_used():
    node(DATA + r"""
const ui={socialKind:"update"},k=socialKit(daily(),now,ui),srt=socialSrt(k.script);
has(srt,"00:00:00,000 -->","--> 00:00:20,000","00:00:05,000","00:00:14,000");not(srt,"NaN","undefined");
ui.social={update1:{from:k.script[1],text:"My <words>."}};
const t=socialTexts(k,ui);assert.equal(t[1].text,"My <words>.");Object.assign(ui,old());has(socialPage(daily(),ui,now),"My &lt;words&gt;.");
ui.social.update1.from="older";assert.equal(socialTexts(k,ui)[1].text,k.script[1]);has(socialPage(daily(),ui,now),"your edit is not used");
""")


def test_incomplete_or_old_news_make_no_prompt_and_claim_nothing():
    node(DATA + r"""
for(const past of[[],[snap(3,[])],[{news:{rows:[]}}]]){
 const ui={socialKind:"update",past:{list:past}},k=socialKit(daily(),now,ui);
 assert(k.missing>0);const page=socialPage(daily(),ui,now);has(page,"News not complete");not(page,"prompt1","Copy the post text","No major news");
}
// A file of the right age with a recap that is too old: the day is still missing, and the old story is not used.
const ui={socialKind:"update",past:{list:[snap(1,[writer("grok","Very old story","No material news",[],80)])]}},k=socialKit(daily(),now,ui);
assert.equal(k.missing,1);not(k.news.map(x=>x.title).join(),"Very old");
""")


def test_none_is_said_only_when_there_is_none():
    node(DATA + r"""
const left=socialKit(daily(),now,{socialKind:"update",socialPick:{news:"none",event:"none"},...old()});
not(left.script.join(" "),"No major news","No big event");
const d=daily();d.news.rows=[writer("grok","No important news","No material news")];
const k=socialKit(d,now,{socialKind:"update",past:{list:[snap(1,[writer("grok","No important news","No material news",[],26)])]}});
assert.equal(k.script[1],"No major news in the last 48 hours.");assert.equal(k.script[2],"No big event listed yet.");
""")


def test_two_important_events_close_together_both_stay():
    node(DATA + r"""
const d=daily();d.news.rows=[writer("grok","A story","No material news",[{time_utc:later(20),name:"US jobs report",importance:3},{time_utc:later(20.5),name:"US inflation release",importance:3},{time_utc:later(20),name:"US Jobs Report",importance:3},{time_utc:later(22),name:"FOMC rate decision",importance:3},{time_utc:later(22.5),name:"US interest rate decision",importance:3}])];
const names=socialKit(d,now,{socialKind:"update",...old()}).events.map(x=>x.name).filter(n=>n!=="Options expiry");
assert.deepEqual(names,["US jobs report","US inflation release","FOMC rate decision"]);
""")


def test_two_writers_with_the_same_headline_count_as_two():
    node(DATA + r"""
const d=daily();d.news.rows=[writer("chatgpt","Same headline","No material news"),writer("grok","Same headline","No material news")];
const k=socialKit(d,now,{socialKind:"update",...old()});assert.equal(k.news[0].title,"Same headline");assert.equal(k.news[0].writers,2);
""")


def test_each_weekday_has_its_video_or_says_that_none_is_planned():
    node(DATA + r"""
// 27 December 2026 is a Sunday.
const days=[0,1,2,3,4,5,6].map(i=>Date.parse("2026-12-27T12:00:00Z")+i*86400000);
assert.deepEqual(days.map(t=>socialKind({},t)),["week","update","update","update","update","update","update"]);
assert.deepEqual(days.map(socialPlanned),[true,true,false,true,false,true,false]);
has(socialPage(daily(),{},days[2]),"No video is planned today");not(socialPage(daily(),{},days[1]),"No video is planned today");
""")


def test_voices_and_foufi_are_in_the_proposal():
    node(DATA + r"""
const said=(h,who,text,more={})=>({said_utc:ago(h),who,text,topic:"interest_rates",url:"https://example.com/v",source:"x",...more});
const ui={socialKind:"update",...old(),muse:{voices:{posted_at:ago(1),rows:[said(3,"Powell","Rates stay high."),said(5,"ECB","One two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen",{words_or_decision:"decision"}),said(60,"Old voice","Too old.")]}},
 foufi:{evening:{at:now-3600000,score:-1,reason:"He waits for lower prices."},morning:null}};
const d=daily();d.news.rows=[writer("grok","A story","No material news")];
let k=socialKit(d,now,{...ui,socialPick:{event:"none",voice:ago(5)+" ECB"}});
assert.deepEqual(k.voices.map(v=>v.who),["ECB","Powell"]); // the decision first, the old one is not offered
assert.equal(k.third,"voice");assert.equal(k.script[2],"A key voice spoke on interest rates. Separately, one analyst is negative on Bitcoin."); // a long quote is not cut
has(socialPrompt1(k,k.script),'"IMPORTANT VOICE"');
not([socialPrompt1(k,k.script),socialPrompt2(k,k.script),socialSrt(k.script),k.post].join(" "),"Foufi"); // never in the video or the post
not([socialPrompt1(k,k.script),socialPrompt2(k,k.script),socialSrt(k.script),k.post].join(" "),"ECB","Powell");
k=socialKit(d,now,ui);assert.equal(k.third,"event");has(k.script[2],"Coming up: Options expiry","one analyst");not(k.script[2],"ECB");
k=socialKit(d,now,{...ui,socialPick:{event:"none",voice:ago(3)+" Powell",foufi:"none"}});assert.equal(k.script[2],"The former Federal Reserve chair: Rates stay high.");
const page=socialPage(d,ui,now);has(page,"The proposed video","Grok ✓","Important voices ✓ 2","Foufi ✓","He waits for lower prices.");
has(socialPage(d,{socialKind:"update",...old()},now),"Important voices (not read yet)","Foufi (not read yet)");
assert(showsFoufi(route("#social")));
""")


def test_the_video_gives_the_function_not_the_name():
    node(DATA + r"""
assert.equal(socialWho("Donald Trump"),"The US President");assert.equal(socialWho("Someone New"),"A key voice");
assert.equal(socialNoNames("News: President Trump signs an order."),"News: The US President signs an order.");
assert.equal(socialNoNames("Markets wait for Fed Chair Powell."),"Markets wait for the former Federal Reserve chair.");
assert.equal(socialNoNames("A talk with the President Xi."),"A talk with China's President.");
assert.equal(socialNoNames("Trump Media buys more."),"Trump Media buys more.");
const d=daily();d.news.rows=[writer("grok","Trump and Musk talk about tariffs","No material news")];
const k=socialKit(d,now,{socialKind:"update",...old(),socialPick:{event:"none",voice:ago(3)+" Donald Trump"},muse:{voices:{posted_at:ago(1),rows:[{said_utc:ago(3),who:"Donald Trump",text:"one two three four five six seven eight nine ten eleven twelve thirteen",topic:"trade",url:"https://example.com/v",source:"x"}]}}});
assert.equal(k.script[1],"News: The US President and the Tesla chief talk about tariffs.");assert.equal(k.script[2],"The US President spoke on trade.");
not(socialPrompt1(k,k.script),"Trump","Musk");
""")


def test_the_prompts_come_only_after_the_whole_text_is_read():
    node(DATA + r"""
const ui={socialKind:"update",...old()},d=daily(),k=socialKit(d,now,ui),said=k.script;
const locked=socialPage(d,ui,now);has(locked,"Does the text make sense?","Tick step 2");not(locked,'id="socialprompt1"');
const open=socialPage(d,{...ui,socialOk:said.join("\n")},now);has(open,'id="socialprompt1"','id="socialprompt2"');
not(socialPage(d,{...ui,socialOk:"an older text"},now),'id="socialprompt1"');
has(socialCheck(said),"mean something","1: "+said[0],"4: "+said[3]);
assert.equal(socialDoubts(["The US President spoke on trade.","A key voice says no."]).length,2);assert.deepEqual(socialDoubts(["Rates stay high."]),[]);
has(socialPrompt1(k,said),"half a second at most");
const long={voices:{posted_at:ago(1),rows:[{said_utc:ago(3),who:"Donald Trump",text:"one two three four five six seven eight nine ten eleven twelve thirteen",topic:"trade",url:"https://example.com/v",source:"x"}]}};
assert.equal(socialKit(d,now,{...ui,muse:long}).voice,null); // a voice without its words is not chosen by itself
""")


def test_muse_words_are_used_only_with_the_same_numbers_and_warning():
    node(DATA + r"""
const said=["Bitcoin: $47,700 to $51,300.","News: Rates stay high.","One subject.","Chainlink: $7.17 to $7.88. Study only, not financial advice."];
let r=socialAnswer("Here:\n1: Next day, Bitcoin: $47,700 to $51,300.\n**2:** Rates may stay high, says Powell.\n3. A new subject.\n4: Chainlink, $7.17 to $7.88. Study only, not financial advice.",said);
assert.deepEqual(r.lines,["Next day, Bitcoin: $47,700 to $51,300.","Rates may stay high, says the former Federal Reserve chair.","A new subject.","Chainlink, $7.17 to $7.88. Study only, not financial advice."]);
r=socialAnswer("1: Bitcoin: $50,000 to $51,300.\n2: Foufi says so.\n3: Fine.\n4: Chainlink: $7.17 to $7.88. Buy now.",said);
assert.deepEqual(r.lines,[said[0],said[1],"Fine.",said[3]]);has(r.note,"line 1, 2, 4");
assert.equal(socialAnswer("It looks good.",said).lines,null);
has(socialPage(daily(),{socialKind:"update",...old(),musePaste:"<b>"},now),"Muse check","&lt;b&gt;");
""")


def test_the_page_is_in_the_menu_and_the_script_file_calls_no_service():
    js = (SITE / "social.js").read_text()
    assert '<script src="social.js" defer></script>' in HTML
    assert not any(x in js for x in ("fetch(", "XMLHttpRequest", "sendBeacon", "localStorage", "private/"))
