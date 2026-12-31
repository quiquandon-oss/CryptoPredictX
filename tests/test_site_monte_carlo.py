"""The Monte Carlo screen: only finished days, no look at a later day, the same draws each time, and no range from bad data."""
from tests.test_site_contract import node

SERIES = r"""
const D=Math.floor(now/DAY),wave=i=>100*Math.exp(.03*Math.sin(i*1.7)+.02*Math.sin(i*.31));
// Daily bars of Hyperliquid: n finished days up to yesterday, then the running day.
const bars=(n=600,price=wave)=>Array.from({length:n+1},(_,k)=>({t:(D-n+k)*DAY,c:String(price(k)),v:"5"}));
const DAYS=mcDays(bars(),now);
"""


def test_only_finished_days_with_trading_and_without_a_gap_are_used():
    node(SERIES + r"""
assert.equal(DAYS.length,600);assert.equal(DAYS.at(-1)[0],D-1); // the running day is left out
const quiet=bars();for(let k=0;k<50;k++)quiet[k].v="0";assert.equal(mcDays(quiet,now).length,550); // old bars without volume
const gap=bars();gap.splice(40,1);assert.equal(mcDays(gap,now).length,559); // only the days after the gap
const bad=bars();bad[100].c="0";assert.equal(mcDays(bad,now).length,499);
assert.equal(mcDays(bars().slice(0,-2),now),null); // yesterday is missing
assert.equal(mcDays(bars(400),now),null); // too short to test it
for(const x of [null,{},[],"x",[{}]])assert.equal(mcDays(x,now),null);
""")


def test_a_range_never_uses_a_later_day_and_is_the_same_each_time():
    node(SERIES + r"""
const later=DAYS.map((d,i)=>i>500?[d[0],d[1]*3]:d);
assert.deepStrictEqual(mcPaths(DAYS,500,"BTC",200,30),mcPaths(later,500,"BTC",200,30));
assert.deepStrictEqual(mcNow(DAYS,"BTC"),mcNow(DAYS,"BTC"));
assert.notDeepStrictEqual(mcNow(DAYS,"BTC").fan,mcNow(DAYS,"ETH").fan);
""")


def test_the_range_has_no_direction_and_is_in_order():
    node(SERIES + r"""
// A price that rises by the same step each day: the average move is taken out, so nothing is left to draw.
const up=mcDays(bars(600,k=>100*Math.exp(.01*k)),now),flat=mcNow(up,"BTC");
for(const q of flat.fan[30])assert(Math.abs(q/flat.close-1)<1e-9);assert.equal(flat.fall[30],0);
const m=mcNow(DAYS,"BTC");assert.equal(m.fan.length,31);assert.equal(m.hist.length,91);
for(const q of m.fan.slice(1))assert(q.every((v,i)=>v>0&&(!i||v>=q[i-1])));
assert(m.fall[7]<=m.fall[30]&&m.fall[30]<=1);
assert.deepStrictEqual(mcQuantiles(Float64Array.from({length:101},(_,i)=>100-i),1,1),[2.5,10,50,90,97.5]);
""")


def test_the_test_on_past_days_counts_each_day_once_in_any_part_size():
    node(SERIES + r"""
const whole=mcTestStep(DAYS,"BTC",mcTestStart(),1e9),parts=mcTestStart();while(!parts.done)mcTestStep(DAYS,"BTC",parts,37);
assert.deepStrictEqual(parts,whole);
assert.deepStrictEqual(MC_H.map(h=>whole.n[h][0]),[234,228,205]); // 600 days, a window of 365 moves
for(const h of MC_H)assert(whole.n[h][1]<=whole.n[h][2]&&whole.n[h][2]<=whole.n[h][0]);
assert.equal(whole.past.length,26);assert.equal(whole.past.at(-1)[0],D-1);assert.equal(whole.past.at(-1)[6],DAYS.at(-1)[1]);
""")


def test_the_screen_shows_ranges_or_says_why_it_cannot():
    node(SERIES + r"""
const page=(mc,t=now)=>show("overview/montecarlo",make(),{mc},t),clean=h=>not(h,"undefined","NaN","has a problem</h2>");
assert.deepStrictEqual(Object.keys(SUB.overview).slice(0,2),["forecast","montecarlo"]);
const wait=page();has(wait,">Monte Carlo</button>","Calculating");not(wait,'class="cs"');clean(wait); // no forecast on the coin tiles
for(const mc of [{BTC:null},{BTC:{now:null}}]){const h=page(mc);has(h,"No ranges now");clean(h);}
const x={now:mcNow(DAYS,"BTC"),test:mcTestStart()},early=page({BTC:x});has(early,"likely price range","Not a forecast of direction","Testing this method","Within 30 days");not(early,"Past 7-day ranges");clean(early);
mcTestStep(DAYS,"BTC",x.test,1e9);const full=page({BTC:x});has(full,"Past 7-day ranges","not a live record","outside:","19 in 20","Hyperliquid");clean(full);
for(const h of MC_H){const q=x.now.fan[h];has(full,coinUsd(q[1])+" to "+coinUsd(q[3]),">"+mcMove(q[1],x.now.close)+" / "+mcMove(q[3],x.now.close)+"<");} // the exact prices stay readable
assert.equal(mcMove(82,100),"−18%");assert.equal(mcMove(119,100),"+19%");assert.equal(mcMove(100.2,100),"0%");
const old=page({BTC:x},now+DAY);has(old,"No ranges now");not(old,"likely price range"); // yesterday's numbers are never shown as today's
has(show("help"),"What is Monte Carlo?");
""")


def test_explanations_are_closed_until_the_information_button_and_warnings_stay_visible():
    node(SERIES + r"""
const x={now:mcNow(DAYS,"BTC"),test:mcTestStart()};mcTestStep(DAYS,"BTC",x.test,1e9);
const page=(open=[])=>show("overview/montecarlo",make(),{mc:{BTC:x},open});
const shut=page(),seen=shut.replace(/<details class="info"[\s\S]*?<\/details>/g,"");
assert.equal((shut.match(/<details class="info"/g)||[]).length,2);not(shut,'data-grp="mcfan" open','data-grp="mcmethod" open');
has(seen,"Not a forecast of direction","not a live record","close ");not(seen,"10,000 simulated paths","middle line","each with only the prices");
has(page(["mcmethod"]),'data-grp="mcmethod" open');not(page(["mcmethod"]),'data-grp="mcfan" open'); // it stays open after a new draw
""")


def test_a_quiet_day_keeps_the_history_and_a_long_quiet_time_starts_it_again():
    node(SERIES + r"""
const set=(...days)=>{const b=bars();for(const k of days)b[k].v="0";return mcDays(b,now);};
assert.deepStrictEqual(set(300),DAYS);assert.deepStrictEqual(set(300,301,302),DAYS); // kept, with their own close
assert.deepStrictEqual(set(20,21,22,23),DAYS.slice(24)); // four in a row: only the days after them
assert.equal(set(300,301,302,303),null); // too little history is left to test it
const b=bars();b.splice(300,1);b[300].v="0";assert.equal(mcDays(b,now),null); // a missing day is never bridged
""")
