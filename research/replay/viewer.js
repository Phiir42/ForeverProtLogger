"use strict";
const $ = id => document.getElementById(id);
const data = JSON.parse($("run").textContent);
const pulls = data.pulls;
const fmt = (v, digits=0) => Number.isFinite(v) ? v.toLocaleString("en-US", {maximumFractionDigits: digits}) : "—";
const pct = v => Number.isFinite(v) ? fmt(100*v, 1) + "%" : "—";
const sec = v => fmt(v, 2) + " s";
const action = r => (r.yours || "Wait") + " → " + (r.advice || "Wait");
const label = p => p.band === "Single boss" ? "Boss" : p.mobs + (p.mobs === 1 ? " enemy" : " enemies");
const node = (tag, text) => {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
};
function button(name, fn) {
  const b = node("button", name);
  b.onclick = fn;
  return b;
}
function delta(value, spread, key) {
  if (!Number.isFinite(value)) return "—";
  const scale = key === "lowest" ? 100 : 1;
  const digits = ["survival","lowest","skipped","seconds","swings"].includes(key) ? 2 : 0;
  const error = Number.isFinite(spread) ? " ± " + fmt(spread*scale, digits) : "";
  return (value > 0 ? "+" : "") + fmt(value*scale, digits) + error + (scale === 100 ? " pts" : "");
}
function row(table, values, tag="td") {
  const tr = table.insertRow();
  for (const value of values) tr.append(node(tag, value));
}
let pull, selected, moment, frame;
const ways = {"delayed":"After your reaction", "from first action":"From your first action", "instant":"At once"};

const filters = new Map();
function list() {
  const band = $("band").value;
  const visible = filters.get(band) || pulls.filter(p => !band || p.band === band);
  $("total").textContent = visible.length + " of " + pulls.length;
  $("pulls").replaceChildren();
  for (const p of visible) {
    const b = button("", () => openPull(p));
    const bar = node("i","");
    const fill = node("b","");
    bar.append(fill);
    const low = p.log_values.lowest;
    fill.style.width = (Number.isFinite(low) ? 100*low : 0) + "%";
    b.title = "Lowest health " + pct(low) + " · " + p.moments.length + " decisions";
    b.append(node("strong", "#" + p.index), node("span", label(p)), node("span", pct(low)), bar);
    b.dataset.index = p.index;
    $("pulls").append(b);
  }
  openPull(visible.find(p => p.index === data.branchPull) ||
           visible.find(p => p.choices.some(c => c.summary === 0)) || visible[0]);
}
function openPull(p) {
  pause();
  pull = p;
  for (const b of $("pulls").children) {
    const active = b.dataset.index === String(p.index);
    b.setAttribute("aria-current", String(active));
    if (active) b.scrollIntoView({block:"nearest", inline:"nearest"});
  }
  $("title").textContent = "Pull " + p.index + " · " + label(p);
  partyPanel(p);
  $("meta").textContent = p.start.slice(11,19) + "  /  " + sec(p.seconds) + "  /  " + p.moments.length + " decisions";
  $("time").max = Math.max(0, p.seconds, ...p.moments.map(m=>m.t));
  $("choice").replaceChildren();
  p.moments.forEach((m,i) => $("choice").add(new Option(sec(m.t) + "   ·   " + action(p.choices[m.choice]), i)));
  for (const [key,name] of Object.entries(ways)) {
    if (p.advice[key]) $("choice").add(new Option("Complete advice   ·   " + name, key));
  }
  $("events").replaceChildren();
  $("detail").hidden = !p.events.length;
  for (const [t,type,v] of p.events) {
    const b = button("", () => seek(t));
    b.append(node("span", sec(t)),node("strong", type),node("span", v));
    $("events").append(b);
  }
  const focus = p.moments.findIndex(m => data.branchPull === p.index ? m.branch : p.choices[m.choice].summary === 0);
  choose(p.moments.length ? String(Math.max(0,focus)) : $("choice").value);
}

function choose(value) {
  pause();
  $("choice").value = value;
  selected = value;
  moment = pull.moments[value];
  seek(moment?.t ?? 0);
  compare();
}
function seek(t) {
  pause();
  $("time").value = t;
  draw();
}
function pause() {
  cancelAnimationFrame(frame);
  frame = null;
  $("play").textContent = "Play";
}
$("play").onclick = () => {
  if (frame !== null) return pause();
  const start = performance.now(), end = +$("time").max;
  const initial = +$("time").value >= end ? 0 : +$("time").value;
  $("play").textContent = "Pause";
  function tick(now) {
    $("time").value = Math.min(end, initial + (now-start)/1000);
    draw();
    if (+$("time").value >= end) pause();
    else frame = requestAnimationFrame(tick);
  }
  frame = requestAnimationFrame(tick);
};
function step(d) {
  const marks = pull.moments;
  const i = marks.indexOf(moment);
  if (moment && Math.abs(moment.t - +$("time").value) < .005) return choose(String(i+d));
  const at = +$("time").value;
  const j = d > 0 ? marks.findIndex(m => m.t > at) : marks.findLastIndex(m => m.t < at);
  if (j >= 0) choose(String(j));
}
$("back").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("choice").onchange = e => choose(e.target.value);
$("time").oninput = pauseAndDraw;
function pauseAndDraw() { pause(); draw(); }

// Each native sample holds until a new reading. Isolated disagreement samples are points.
const ns = "http://www.w3.org/2000/svg";
function svg(parent, tag, attrs) {
  const el = document.createElementNS(ns,tag);
  for (const [name,v] of Object.entries(attrs)) el.setAttribute(name,v);
  parent.append(el);
  return el;
}
function chart() {
  const plot = $("plot");
  plot.replaceChildren();
  const w = Math.max(200,plot.clientWidth), length = Number($("time").max) || 1;
  const x = t => 6 + (w-12)*t/length, y = v => 108-98*v;
  const graph = svg(plot, "svg", {viewBox:"0 0 "+w+" 152",role:"img","aria-label":"Health, mana and decisions over time"});
  for (const v of [0,.5,1]) svg(graph,"line",{x1:6,x2:w-6,y1:y(v),y2:y(v),stroke:"#35414d"});
  for (const [series,color] of [[pull.health,"var(--hp)"],[pull.mana,"var(--mp)"]]) {
    if (!series.length) continue;
    const d = series.map(([t,v],i) => (i ? " H" + x(t) + " V" : "M"+x(t)+" ") + y(v)).join("");
    svg(graph,"path",{d:d+" H"+x(length),stroke:color,"stroke-width":2,fill:"none"});
  }
  pull.moments.forEach((m,i) => {
    if (!pull.mana.length && Number.isFinite(m.mana))
      svg(graph,"circle",{cx:x(m.t),cy:y(m.mana),r:3.5,fill:"var(--mp)"});
    const mark = svg(graph,"rect",{x:x(m.t)-3,y:115,width:6,height:11,rx:2,fill:m===moment?"white":"var(--gold)"});
    mark.onclick = e => {e.stopPropagation();choose(String(i));};
    svg(mark,"title",{}).textContent = sec(m.t) + " · " + action(pull.choices[m.choice]);
  });
  for (const v of [0,.25,.5,.75,1])
    svg(graph,"text",{x:x(length*v),y:146,"text-anchor":v===0?"start":v===1?"end":"middle",fill:"#a5b4c5","font-size":12}).textContent = sec(Math.round(length*v*10)/10);
  const cursor = svg(graph,"line",{y1:0,y2:127,stroke:"white","pointer-events":"none"});
  graph.onclick = e => {
    const px = e.clientX - graph.getBoundingClientRect().left;
    const near = pull.moments.findIndex(m => Math.abs(x(m.t)-px) <= 5);
    if (near >= 0) choose(String(near));
    else seek(length*(px-6)/(w-12));
  };
  return t => {
    cursor.setAttribute("x1",x(t));
    cursor.setAttribute("x2",x(t));
  };
}
let move;
function draw() {
  const t = +$("time").value;
  if (!frame) move = chart();
  move(t);
  $("clock").textContent = sec(t);
  const marks = pull.moments;
  const at = moment && Math.abs(moment.t-t)<.005;
  $("back").disabled = at ? moment===marks[0] : !marks.some(m=>m.t<t);
  $("next").disabled = at ? moment===marks.at(-1) : !marks.some(m=>m.t>t);
  const hp = pull.health.findLast(r=>r[0]<=t)?.[1];
  const mana = pull.mana.length ? pull.mana.findLast(r=>r[0]<=t)?.[1] : at ? moment.mana : null;
  const blue = node("span","Mana " + pct(mana));
  blue.className = "mp";
  $("readings").replaceChildren(pull.health.length ? "Health "+pct(hp) : "Lowest health "+pct(pull.log_values.lowest), "    ·    ", blue);
  const facts = $("facts");
  facts.replaceChildren();
  if (at) {
    facts.append(node("strong", action(pull.choices[moment.choice])), "  ·  "+moment.alive+" alive  ·  "+moment.attacking+" attacking you");
    if (moment.utility?.length) facts.append("  ·  Nearby casts include "+moment.utility.join(", "));
  } else {
    const next = marks.find(m=>m.t>t);
    facts.textContent = next ? "Next decision at " + sec(next.t) + "  ·  " + action(pull.choices[next.choice]) : "No later disagreement recorded.";
  }
  const event = pull.events.findLastIndex(r=>r[0]<=t);
  if (event>=0) {
    const [time,type,v] = pull.events[event];
    facts.append(node("p","Last event at "+sec(time)+"  ·  "+type+" "+v));
  }
  $("events").querySelector(".active")?.classList.remove("active");
  $("events").children[event]?.classList.add("active");
}

function single() {
  const panel = $("branch");
  panel.replaceChildren();
  panel.hidden = pull.index !== data.branchPull || !moment;
  if (panel.hidden) return;
  if (!moment.branch) {
    panel.append(node("p","This decision could not be matched unambiguously in the current replay."));
    return;
  }
  const wrap = node("div",""), t = node("table","");
  wrap.className = "scroll";
  row(t,["Pull","Start mana","End mana","Lowest health","Damage taken","Threat"],"th");
  for (const r of moment.branch)
    row(t,["#"+r.index,...["open","mana_end","lowest","taken","threat"].map(k=>delta(r.effect[k],r.noise[k],k))]);
  wrap.append(t);
  panel.append(node("h3","Change only the decision at "+sec(moment.t)),wrap,
    node("p","Changes against the same adaptive replay of your casts over "+data.branchTrials+
      " paired trials. Later rows appear only where the mana carried or an outcome changed. Both replays can substitute cheaper spells using the recorded cooldown schedule."),
    node("h3","Saved pattern comparison"));
}
function scrollTable(panel, headings) {
  const wrapper = node("div",""), table = node("table","");
  wrapper.className = "scroll";
  row(table,headings,"th");
  wrapper.append(table);
  panel.append(wrapper);
  return table;
}

function partyPanel(p) {
  const panel = $("party"), r = p.party;
  panel.hidden = r === undefined;
  panel.replaceChildren(node("h2","What if I picked up loose enemies?"));
  if (panel.hidden) return;
  if (!r) {
    panel.append(node("p","No matching party window for this pull."));
    return;
  }
  if (r.model) {
    const n = r.alternative.redirects;
    panel.append(node("p","The forecast chooses every enemy target and heal by rule. The replay follows the log. The switch follows it too, but moved "+
      fmt(n)+" of your attacks to enemies in reach that were on a teammate. Compare the switch with the replay."));
  }
  const sides = [["Log",r.observed],["Forecast",r.model],["Replay",r.replay],["Switch",r.alternative]].filter(([,side]) => side);
  const t = scrollTable(panel,["Party","End","Deaths","Kills","Swings at others","Damage to others","Extra swings"]);
  const names = {clear:"Cleared",window:"Fixed window",wipe:"Wipe",unfinished:"Unfinished"};
  for (const [label,s] of sides) {
    const end = (names[s.status] || "—") + (Number.isFinite(s.seconds) ? " · "+sec(s.seconds) : "");
    row(t,[label,end,fmt(s.deaths),fmt(s.kills),fmt(s.off_tank_swings),fmt(s.group_damage),fmt(s.extra_swings)]);
  }
  if (r.dynamic_reason) panel.append(node("p","Fixed window. "+r.dynamic_reason));
  else if (r.model) {
    panel.append(node("p","The party continues until the last kill, a wipe or the simulation limit. Extra swings are estimates. This comparison changes the targets of your attacks independently of the cast study."));
    if (sides.some(([,s]) => s.status!=="clear"))
      panel.append(node("p","One plan did not finish. Less damage can reflect less time fighting."));
    const detail = node("details","");
    detail.append(node("summary","Party kill times by enemy"));
    const times = scrollTable(detail,["Enemy",...sides.map(([name])=>name+" (s)")]);
    for (const i of r.observed.kill_times.keys())
      row(times,["#"+(i+1),...sides.map(([,s])=>fmt(s.kill_times[i],2))]);
    panel.append(detail);
  }
  if (r.group_delta_range) {
    const [a,b] = r.group_delta_range;
    panel.append(node("p","Across model assumptions, the switch changes damage to others by "+delta(a)+" to "+delta(b)+" HP."));
  }
  if (sides.some(([,s]) => Number.isFinite(s.healer_spent) || s.healer_attacks!=null || s.healer_offense_spent!=null)) {
    panel.append(node("h3","Healer"));
    const h = scrollTable(panel,["Plan","Mana spent","Offensive mana","Utility mana","Mana recovered","Mana left","Busy","Too little mana"]);
    for (const [name,s] of sides)
      row(h,[name,fmt(s.healer_spent),fmt(s.healer_offense_spent),fmt(s.healer_utility_spent),fmt(s.healer_recovered),fmt(s.healer_left),
             fmt(s.healer_cast_conflicts),fmt(s.healer_cast_short)]);
    panel.append(node("p","In the forecast, recorded spells compete with generated heals for time and mana. Estimated mana gains include recovery hidden by a payment. Busy and Too little mana count rejected casts. A dash means no reading."));
    const detail = node("details","");
    detail.append(node("summary","Healer attack and cost checks"));
    const audit = scrollTable(detail,["Plan","Attacks","Swings blocked","Unlinked impacts","Missing costs"]);
    for (const [name,s] of sides)
      row(audit,[name,fmt(s.healer_attacks),fmt(s.healer_swings_blocked),fmt(s.healer_unlinked),fmt(s.healer_cost_unknown)]);
    panel.append(detail,node("p","Unlinked impacts may come from earlier casts or passive effects. A missing cost leaves the total incomplete."));
  }
  for (const w of r.warnings) panel.append(node("p",w));
  panel.append(node("h3","Party members"));
  const select = node("select","");
  select.setAttribute("aria-label","Party member outcomes");
  for (const [i,[name]] of sides.entries()) select.add(new Option(name,i));
  if (sides.length>1) panel.append(select);
  const members = node("div","");
  panel.append(members);
  select.onchange = () => {
    members.replaceChildren();
    const t = scrollTable(members,["Member","Lowest health","Damage taken","Healing received","Damage dealt","Died"]);
    for (const m of sides[+select.value][1].members)
      row(t,[m.label,pct(m.low),fmt(m.taken),fmt(m.healed),fmt(m.dealt),m.died==null?"—":m.died?"Yes":"No"]);
  };
  select.onchange();
}

function durationPanel() {
  const panel = $("duration"), d = moment?.dynamic || pull.dynamic;
  panel.replaceChildren();
  panel.hidden = !d;
  if (!d) return;
  panel.append(node("h2","When would the fight end?"),
    node("p",moment?.dynamic ? "Only your choice at "+sec(moment.t)+" changes." :
      "Complete advice using Auto from the first action, with your run’s median reaction time. This comparison is independent of the selection above."));
  if (d.reason) panel.append(node("p",d.reason));
  if (!d.trials) return;
  const a = d.recorded, b = d.alternative;
  panel.append(node("p",d.paired+" of "+d.trials+" pairs killed every enemy on both sides. The last recorded kill was at "+sec(d.logged_s)+"."));
  const counts = scrollTable(panel,["All trials","Your casts","Alternative"]);
  row(counts,["Player deaths",fmt(a.deaths),fmt(b.deaths)]);
  row(counts,["Unfinished fights",fmt(a.unfinished),fmt(b.unfinished)]);
  if (!d.paired) return;
  const t = scrollTable(panel,["Paired kills","Your casts","Alternative","Change"]);
  for (const [k,name] of [["seconds","Duration (s)"],["swings","Incoming swings"],["lowest","Lowest health"],
                          ["taken","Damage taken"],["threat","Threat"],["dealt","Damage dealt"],["mana_end","Mana left"]]) {
    const show = k==="lowest" ? pct : v => fmt(v, k==="seconds" || k==="swings" ? 2 : 0);
    row(t,[name,show(a[k]),show(b[k]),delta(d.effect[k],d.noise?.[k],k)]);
  }
  panel.append(node("p","Means include only pairs where both sides survived and killed every enemy. No new cast starts after the recorded window. The result can favor a risky change when few pairs finish."));
  if (d.enemies?.length) {
    const detail = node("details","");
    detail.append(node("summary","Kill times by enemy"));
    const times = scrollTable(detail,["Enemy","Initial HP","Log (s)","Your casts (s)","Alternative (s)"]);
    for (const m of d.enemies)
      row(times,["#"+(m.slot+1),fmt(m.hp),fmt(m.logged_s,2),fmt(m.recorded_s,2),fmt(m.alternative_s,2)]);
    panel.append(detail);
  }
}

function compare() {
  single();
  durationPanel();
  const c = moment && pull.choices[moment.choice], summary = c && data.patterns[c.summary];
  const table = $("results");
  table.replaceChildren();
  $("scope").textContent = c ? "Changes all "+c.count+" matching decisions in this pull, including the one at "+sec(moment.t)+"."
    : "Replay the full advice in this pull, "+ways[selected]?.toLowerCase()+".";
  row(table,["This pull","Log","Your replay","Alternative","Change"],"th");
  const base = pull.replay;
  for (const [key,label] of [["lowest","Lowest health"],["taken","Damage taken"],["threat","Threat"],["mana_end","Mana left"]]) {
    const show = key==="lowest" ? pct : fmt;
    const a = base[key], b = c ? c.effect[key] : pull.advice[selected]?.[key];
    const diff = Number.isFinite(a) && Number.isFinite(b) ? (c ? b : b-a) : null;
    row(table,[label,show(pull.log_values[key]),show(a),show(diff==null ? null : a+diff),delta(diff,c?.noise[key],key)]);
  }
  $("basis").textContent = "Log threat is estimated from recorded damage. A dash means the reading or comparison is unavailable.";
  const carry = $("carry");
  carry.replaceChildren();
  $("study").hidden = !summary?.study;
  if (!summary) return;
  carry.append(node("h3", "Across the run · " + summary.band));
  carry.append(node("p",action(summary)+" occurred "+summary.instances+" times in "+summary.pulls+" pulls."));
  const across = node("table","");
  row(across,["Change","Damage taken","Threat","Casts skipped"],"th");
  function changes(el, name, r) {
    row(el,[name,...["taken","threat","skipped"].map(k=>delta(r.effect[k],r.noise?.[k],k))]);
  }
  changes(across,"Reset mana each pull",summary);
  if (summary.run) changes(across,"Carry mana forward",summary.run);
  const wrapper = node("div","");
  wrapper.className = "scroll";
  wrapper.append(across);
  carry.append(wrapper,node("p","Saved verdict · "+summary.verdict),node("p",summary.why));
  if (!summary.study) return;
  const s = summary.study, paired = node("table","");
  row(paired,["Change","Lowest health","Damage taken","Threat","Unfilled casts"],"th");
  for (const [label,r] of [["Fixed casts",s.fixed],["Adaptive casts",s.adaptive],["Adaptive less fixed",s.difference]]) {
    row(paired,[label,...["lowest","taken","threat","skipped"].map(k=>delta(r.effect[k],r.noise?.[k],k))]);
  }
  const scroll = node("div","");
  scroll.className = "scroll";
  scroll.append(paired);
  $("study").replaceChildren(node("h2","What if later casts adapt?"),scroll,
    node("p","Separate study · "+data.trials+" paired trials. Each row compares the change to your casts under the same rule. The last row compares those effects. Lowest health is the mean over pulls with casts and readings. The study may use different advice from the saved report."),
    node("p","Cheaper casts per trial with this change: "+fmt(s.replacements,2)+". Without it: "+fmt(s.control_replacements,2)+". The replay looks ahead to avoid cooldown conflicts."));
  for (const a of s.choices || []) {
    $("study").append(node("p",a.cast+" replaced "+a.missed+" "+fmt(a.count,2)+" times per trial."));
  }
}
$("zone").textContent = data.zone;
$("session").textContent = data.session.slice(0,10)+"  ·  Level "+data.level;
for (const band of new Set(pulls.map(p=>p.band))) $("band").add(new Option(band,band));
function shortcut(key, label, predicate) {
  const subset = pulls.filter(predicate);
  if (!subset.length) return;
  filters.set(key,subset);
  $("band").add(new Option(label+" · "+subset.length,key));
}
shortcut("others","Swings at teammates",p=>p.party?.observed.off_tank_swings>0);
shortcut("shared","Both party plans clear",p=>p.party?.replay?.status==="clear" && p.party.alternative.status==="clear");
shortcut("paired","Paired kills",p=>p.dynamic?.paired>0);
$("band").onchange = list;
window.addEventListener("resize", () => {move = chart(); draw();});
list();
