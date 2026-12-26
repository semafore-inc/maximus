// Plays the reaction page with a made-up browser, so that every frame and every click comes exactly when it should.
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const SOURCE = fs.readFileSync(path.join(__dirname, "..", "mac", "web", "reaction.js"), "utf8");
const FRAME = 10;

/** A page whose clock only moves when `run` is called. */
function open(query) {
  let now = 0;
  let frames = [];
  let timers = [];
  const said = [];
  const sent = [];
  const element = () => {
    const classes = new Set();
    const heard = {};
    return {
      heard, style: {}, hidden: true, disabled: false, textContent: "",
      clientWidth: 900, clientHeight: 500, offsetWidth: 72, offsetHeight: 72,
      classList: { add: (name) => classes.add(name), remove: (name) => classes.delete(name), contains: (name) => classes.has(name) },
      addEventListener: (name, act) => { heard[name] = act; },
    };
  };
  const parts = Object.fromEntries(["what", "start", "result", "field", "target"].map((id) => [id, element()]));
  const anywhere = {};
  vm.runInNewContext(SOURCE, {
    URLSearchParams, location: { search: query }, performance: { now: () => now },
    document: { getElementById: (id) => parts[id] },
    requestAnimationFrame: (act) => frames.push(act),
    setTimeout: (act, wait) => timers.push({ act, at: now + wait }),
    addEventListener: (name, act) => { anywhere[name] = act; },
    removeEventListener: (name) => { delete anywhere[name]; },
    fetch: async (address, options) => { sent.push(JSON.parse(options.body)); return { ok: true }; },
    SpeechSynthesisUtterance: function (text) { this.text = text; },
    speechSynthesis: { speak: (one) => said.push(one) },
  });
  const run = (ms) => {
    for (const end = now + ms; now < end;) {
      now += FRAME;
      const due = timers.filter((timer) => timer.at <= now);
      timers = timers.filter((timer) => timer.at > now);
      due.forEach((timer) => timer.act());
      const drawn = frames;
      frames = [];
      drawn.forEach((act) => act(now));
    }
  };
  const event = (target) => ({ target, timeStamp: now, isTrusted: true });
  const click = (target, more = {}) => {
    anywhere.pointerdown?.({ ...event(target), ...more });
    parts.field.heard.pointerdown({ ...event(target), ...more });
  };
  parts.start.heard.click(event(parts.start));
  const untilGreen = () => { while (!parts.target.classList.contains("go")) run(FRAME); };
  return { parts, run, click, sent, said, untilGreen, key: () => anywhere.keydown(event(null)) };
}

test("the time runs from the frame that shows green", () => {
  const { parts, run, click, sent, untilGreen } = open("?kind=green&rounds=2");
  click(parts.target); // red
  untilGreen();
  run(FRAME + 200); // one frame until it can be seen
  click(parts.field); // beside it
  click(parts.target, { isTrusted: false }); // by a script
  click(parts.target);
  assert.equal(parts.target.classList.contains("go"), false);
  untilGreen();
  run(FRAME + 350);
  click(parts.target);
  const [{ seconds, ...said }] = sent;
  assert.deepEqual(said, { kind: "green", times_ms: [200, 350], hits: 2, misses: 1, early: 1 });
  assert.ok(seconds > 2 && seconds < 8);
  assert.match(parts.result.textContent, /Median 275 ms, slowest tenth 350 ms\. 2 hits, 1 misses, 1 too early/);
});

test("the circle jumps after each hit", () => {
  const { parts, run, click, sent } = open("?kind=jump&rounds=3");
  const places = new Set();
  for (let n = 0; n < 3; n += 1) {
    run(2 * FRAME + 100);
    places.add(`${parts.target.style.left} ${parts.target.style.top}`);
    click(parts.target);
  }
  assert.equal(places.size, 3);
  assert.deepEqual(sent[0].times_ms, [100, 100, 100]);
});

test("the circle glides inside the field until the time is up", () => {
  const { parts, run, click, sent } = open("?kind=glide&seconds=20");
  run(2 * FRAME + 50);
  click(parts.target);
  run(2 * FRAME + 70);
  click(parts.target);
  let last = null;
  for (let n = 0; n < 1900; n += 1) {
    run(FRAME);
    const at = [parts.target.style.left, parts.target.style.top].map((text) => Number.parseInt(text, 10));
    assert.ok(at[0] >= 0 && at[0] <= 828 && at[1] >= 0 && at[1] <= 428, String(at));
    if (last && n > 5) assert.ok(Math.hypot(at[0] - last[0], at[1] - last[1]) <= 5); // one speed, not several at once
    last = at;
  }
  assert.equal(sent.length, 0);
  run(1000);
  assert.deepEqual(sent.map((one) => [one.hits, one.times_ms, one.seconds]), [[2, [50, 70], 20]]);
});

test("a step before the end of the sentence has a time below zero", () => {
  const early = open("?kind=sentence");
  early.run(400);
  early.click(early.parts.target);
  early.run(250);
  early.said[0].onend();
  assert.deepEqual([early.sent[0].times_ms, early.sent[0].hits], [[-250], 1]);
  const late = open("?kind=sentence");
  late.said[0].onend();
  late.run(800);
  late.key();
  assert.deepEqual([late.sent[0].times_ms, late.sent[0].hits, late.sent[0].misses], [[800], 0, 1]);
});

test("the same places and waits come every time", () => {
  const places = [open("?kind=jump"), open("?kind=jump"), open("?kind=jump&seed=2")].map(({ parts, run }) => {
    run(100);
    return parts.target.style.left;
  });
  assert.equal(places[0], places[1]);
  assert.notEqual(places[0], places[2]);
});
