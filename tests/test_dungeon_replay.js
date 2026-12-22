// Run with node tests/test_dungeon_replay.js. Use synthetic decisions and no browser or combat log.
"use strict";
const assert = require("node:assert/strict");

class Element {
  constructor(tag) {
    this.tag = tag;
    this.style = {};
    this.dataset = {};
    this.classList = {add() {}, remove() {}};
    this.children = [];
    this.value = "";
    this.clientWidth = 600;
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; this.value = ""; }
  insertRow() {
    const tr = new Element("tr");
    this.append(tr);
    return tr;
  }
  add(o) {
    if (!this.children.length) this.value = o.value;
    this.append(o);
  }
  setAttribute(k,v) { this[k] = v; }
  scrollIntoView() {}
  querySelector() { return null; }
}

const element = id => elements.get(id);
const elements = new Map();
const html = require("node:fs").readFileSync(require.resolve("../tools/replay/viewer.html"), "utf8");
for (const match of html.matchAll(/<(\w+) [^>]*?id="(\w+)"/g)) elements.set(match[2],new Element(match[1]));
global.document = {
  getElementById:element, createElement:tag => new Element(tag), createElementNS:(_,tag) => new Element(tag),
};
global.window = {addEventListener() {}};
global.Option = class {constructor(label, value) { this.value = String(value); }};
global.cancelAnimationFrame = () => {};
const p = {
  start:"2026-12-18T19:00:00", band:"5+ attackers", index:55, mobs:11, seconds:20,
  log_values:{lowest:.6}, replay:{threat:100,lowest:.5}, advice:{delayed:{threat:200}},
  events:[[2,"Cast","Holy Strike"]], health:[[1,.7]], mana:[[1,.3],[8,0]],
  moments:[{choice:0,t:2,alive:8,attacking:5},{choice:0,t:7,alive:6,attacking:4}],
  choices:[{summary:0,yours:null,advice:"Seal of Fury",count:2,effect:{threat:20},noise:{threat:4}}],
};
const study = {effect:{threat:10}};
element("run").textContent = JSON.stringify({
  zone:"Temple",session:p.start,level:54,trials:4,branchPull:55,branchTrials:4,
  pulls:[p,{...p,index:60,band:"Single boss",moments:[],choices:[],health:[],events:[],mana:[]}],
  patterns:[{...p.choices[0],band:p.band,pulls:1,instances:2,run:study,
    study:{fixed:study,adaptive:study,difference:study}}],
});
const doc = JSON.parse(element("run").textContent);
doc.pulls[0].moments[0].branch = [{index:55,effect:{open:0,threat:30},noise:{threat:5}}];
element("run").textContent = JSON.stringify(doc);
require("../tools/replay/viewer.js");
assert.equal(element("branch").hidden,false);
assert.equal(element("branch").children[1].children[0].children[1].children[5].textContent,"+30 ± 5");
assert.equal(element("clock").textContent,"2 s");
assert.equal(element("results").children[3].children[4].textContent,"+20 ± 4");
assert.equal(element("study").hidden,false);
element("next").onclick();
assert.equal(element("clock").textContent,"7 s");
assert.match(element("branch").children[0].textContent,/could not be matched/);
element("back").onclick();
assert.equal(element("clock").textContent,"2 s");
element("choice").onchange({target:{value:"delayed"}});
assert.equal(element("results").children[3].children[4].textContent,"+100");
assert.equal(element("study").hidden,true);
element("band").value = "Single boss";
element("band").onchange();
assert.equal(element("pulls").children.length,1);
assert.equal(element("detail").hidden,true);
assert.equal(element("next").disabled,true);
assert.equal(element("carry").children.length,0);
