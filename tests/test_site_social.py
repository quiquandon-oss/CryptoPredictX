"""The Social page: the video kit for Google Flow. It never says old numbers and always says it is not advice."""
from pathlib import Path

from tests.test_site_contract import HTML, node

SITE = Path(__file__).resolve().parents[1] / "site"
DATA = r"""
const cone=(price)=>({call:"NEUTRAL",probs:[.3,.3,.4],move_pct:.1,prices:[.97,.98,.985,.99,1,1.01,1.015,1.02,1.03].map(x=>price*x)});
const forecast=(price)=>({latest:{origin_utc:"2026-12-24T15:00:00Z",price,models:{chronos:{"24h":cone(price)}}}});
const item=(title,links=["https://example.com/a"],weight=25)=>({title,links,weight});
const writer=(source,macro,link,events=[])=>({source,status:"ok",recap:{status:"ok",sections:{macro:item(macro)},coins:{LINK:item(link)},events}});
const later=h=>new Date(now+h*3600000).toISOString().slice(0,19)+"Z";
const daily=()=>{const d=make();d.page.forecasts=forecast(49120);d.page.more={LINK:{forecasts:forecast(7.34)}};d.muse=undefined;
 d.news={rows:[writer("chatgpt","Fed minutes signal more rate rises","No important LINK news",[{time_utc:later(20),name:"US jobs report",importance:3},{time_utc:later(100),name:"Far event",importance:3}]),
  writer("grok","Fed minutes show more rate hikes likely","No major LINK news",[{time_utc:later(5),name:"Small speech",importance:1}])]};return d;};
const old=()=>({past:{list:[{news:{rows:[writer("grok","Exchange hack hits record","Chainlink signs a large bank",[{time_utc:later(30),name:"Options expiry",importance:2}])]}}]}});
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
assert.equal(k.script[1],"News: Exchange hack hits record.");assert.equal(k.script[2],"No big event in the next 48 hours.");
assert.equal(k.script[3],"Chainlink: $7.11 to $7.57. Study only, not financial advice.");
const page=socialPage(daily(),ui,now);has(page,'value="none" checked',"check ↗");
""")


def test_the_prompts_carry_the_brand_the_numbers_and_the_warning():
    node(DATA + r"""
const k=socialKit(daily(),now,{socialKind:"update"}),a=socialPrompt1(k,k.script),b=socialPrompt2(k,k.script);
has(a,"14-second","9:16","CryptoPredict X","NOT FINANCIAL ADVICE",'"BTC $47,600 – $50,600"',"TEST FORECAST","Scene 3, 9 to 14 seconds",k.script[0]);not(a,"Scene 4","undefined","NaN");
has(b,"Extend this video by 6 seconds","CryptoPredict X",'"LINK $7.11 – $7.57"',"For study only. Not financial advice.",k.script[3]);not(b,"undefined","NaN");
has(SOCIAL_BRANDING,"CryptoPredict X","study only","not financial advice","logo");
has(k.post,"CryptoPredict X","For study only. Not financial advice.");
""")


def test_the_week_uses_the_daily_closes_and_is_the_default_on_sunday():
    node(DATA + r"""
const d0=Math.floor(now/86400000)-1,ui={socialKind:"week",week:{BTC:{day:d0,close:49000,change:2.14,low:45050,high:53020},LINK:{day:d0,close:7.3,change:-1.2,low:6.505,high:8.104}}};
const k=socialKit(daily(),now,ui);
assert.equal(k.script[0],"Bitcoin this week: up 2.1%. Next 7 days: $45,000 to $53,100.");
has(k.script[2],"Next week: ");has(k.script[3],"down 1.2% this week","$6.50 to $8.11","not financial advice");
has(socialPrompt1(k,k.script),"weekly recap","NOT A FORECAST");has(k.events.map(x=>x.name).join(),"Far event");assert.equal(k.missing,6);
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
const page=socialPage(d,{socialKind:"update"},now);has(page,"A &lt;b&gt;story");not(page,"A <b>story");
""")


def test_the_captions_cover_20_seconds_and_an_edit_for_old_data_is_not_used():
    node(DATA + r"""
const ui={socialKind:"update"},k=socialKit(daily(),now,ui),srt=socialSrt(k.script);
has(srt,"00:00:00,000 -->","--> 00:00:20,000","00:00:05,000","00:00:14,000");not(srt,"NaN","undefined");
ui.social={update1:{from:k.script[1],text:"My <words>."}};
const t=socialTexts(k,ui);assert.equal(t[1].text,"My <words>.");has(socialPage(daily(),ui,now),"My &lt;words&gt;.");
ui.social.update1.from="older";assert.equal(socialTexts(k,ui)[1].text,k.script[1]);has(socialPage(daily(),ui,now),"your edit is not used");
""")


def test_the_page_is_in_the_menu_and_the_script_file_calls_no_service():
    js = (SITE / "social.js").read_text()
    assert '<script src="social.js" defer></script>' in HTML
    assert not any(x in js for x in ("fetch(", "XMLHttpRequest", "sendBeacon", "localStorage", "private/"))
