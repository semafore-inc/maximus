// Takes the time from a change that can be seen (or the end of a sentence) until the click.
// Both times are on the page's own clock. Clicks made by a script do not count.
"use strict";

const asked = new URLSearchParams(location.search);
const KINDS = {
  green: "Press Start. Then click the circle each time it turns green, until this page says that it is finished.",
  jump: "Press Start. Then click the circle as fast as you can. It jumps to another place after each click.",
  glide: "Press Start. Then click the moving circle as often as you can, until this page says that it is finished.",
  sentence: "Press Start. The page says a sentence aloud. The time runs from its end until the first click or key.",
};
const kind = Object.hasOwn(KINDS, asked.get("kind")) ? asked.get("kind") : "green";
const number = (name, usual, most) => Math.min(most, Math.max(1, Number.parseInt(asked.get(name), 10) || usual));
const ROUNDS = number("rounds", kind === "sentence" ? 1 : 20, 500);
const SECONDS = number("seconds", 30, 300);
const SPEED = 260; // Points a second, for the gliding circle.

const [what, start, result, field, target] = ["what", "start", "result", "field", "target"].map((id) => document.getElementById(id));
what.textContent = KINDS[kind];

// The same places and waits every time, so that two runs can be compared.
let seed = number("seed", 1, 2 ** 31);
function random() {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}

let times = [];
let [hits, misses, early] = [0, 0, 0];
let shownAt = null; // When the change could be seen. null: there is nothing to click yet.
let began = 0;
let running = false;

// The frame after the one that draws the change begins when the change is on the screen.
function show(change) {
  shownAt = null;
  requestAnimationFrame(() => {
    change();
    requestAnimationFrame((at) => { if (running) shownAt = at; });
  });
}

const room = () => [field.clientWidth - target.offsetWidth, field.clientHeight - target.offsetHeight];
function place(x, y) {
  target.style.left = `${Math.round(x)}px`;
  target.style.top = `${Math.round(y)}px`;
}
function jump() {
  const [width, height] = room();
  place(random() * width, random() * height);
}

function waitForGreen() {
  target.classList.remove("go");
  shownAt = null;
  setTimeout(() => { if (running) show(() => target.classList.add("go")); }, 1000 + random() * 2500);
}

function glide() {
  const [width, height] = room();
  let [x, y] = [random() * width, random() * height];
  const angle = random() * 2 * Math.PI;
  let [dx, dy] = [Math.cos(angle) * SPEED, Math.sin(angle) * SPEED];
  let last = null;
  const mine = hits;
  const move = (at) => {
    if (!running || hits !== mine) return;
    const passed = last === null ? 0 : Math.min(0.1, (at - last) / 1000);
    last = at;
    x += dx * passed;
    y += dy * passed;
    if (x < 0 || x > width) { dx = -dx; x = Math.min(width, Math.max(0, x)); }
    if (y < 0 || y > height) { dy = -dy; y = Math.min(height, Math.max(0, y)); }
    place(x, y);
    requestAnimationFrame(move);
  };
  requestAnimationFrame(move);
}

function next() {
  if (kind === "green") waitForGreen();
  else if (kind === "jump") show(() => { jump(); target.classList.add("go"); });
  else show(() => { target.classList.add("go"); glide(); });
}

function hit(at) {
  times.push(Math.round(at - shownAt));
  hits += 1;
  shownAt = null;
  if (kind !== "glide" && hits >= ROUNDS) finish(at);
  else next();
}

field.addEventListener("pointerdown", (event) => {
  if (!running || kind === "sentence" || !event.isTrusted) return;
  if (event.target !== target) misses += 1;
  else if (shownAt === null || event.timeStamp < shownAt) early += 1;
  else hit(event.timeStamp);
});

function saySentence() {
  target.classList.add("go");
  place(room()[0] / 2, room()[1] / 2);
  let [ended, first] = [null, null];
  // A step can come before the sentence has ended. Its time is then below zero.
  const settle = () => {
    if (ended === null || first === null || !running) return;
    removeEventListener("pointerdown", note, true);
    removeEventListener("keydown", note, true);
    times.push(Math.round(first.at - ended));
    if (first.good) hits += 1; else misses += 1;
    finish(performance.now());
  };
  const note = (event) => {
    if (!event.isTrusted || first !== null) return;
    first = { at: event.timeStamp, good: event.target === target };
    settle();
  };
  addEventListener("pointerdown", note, true);
  addEventListener("keydown", note, true);
  const said = new SpeechSynthesisUtterance("Click the green circle.");
  said.lang = "en-US";
  said.onend = () => { ended = performance.now(); settle(); };
  said.onerror = () => { running = false; result.textContent = "This browser could not say the sentence."; };
  speechSynthesis.speak(said);
}

const at90 = (sorted) => sorted[Math.ceil(0.9 * sorted.length) - 1];
function middle(sorted) {
  const half = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[half] : (sorted[half - 1] + sorted[half]) / 2;
}

async function finish(at) {
  running = false;
  target.hidden = true;
  const seconds = Math.round((at - began) / 100) / 10;
  const sorted = times.toSorted((a, b) => a - b);
  const said = sorted.length ? `Median ${Math.round(middle(sorted))} ms, slowest tenth ${at90(sorted)} ms. ` : "";
  result.textContent = `Finished. ${said}${hits} hits, ${misses} misses, ${early} too early, ${seconds} s, ` +
    `${Math.round((hits / Math.max(seconds, 0.1)) * 60)} hits a minute.`;
  const body = JSON.stringify({ kind, times_ms: times, hits, misses, early, seconds });
  const answer = await fetch("/result", { method: "POST", headers: { "Content-Type": "application/json" }, body }).catch(() => null);
  if (!answer?.ok) result.textContent += " It could not be saved.";
  start.disabled = false;
}

start.addEventListener("click", (event) => {
  if (!event.isTrusted) return;
  start.disabled = true;
  [times, hits, misses, early] = [[], 0, 0, 0];
  [running, began] = [true, event.timeStamp];
  result.textContent = "";
  target.hidden = false;
  target.classList.remove("go");
  if (kind === "sentence") { saySentence(); return; }
  jump();
  if (kind === "glide") setTimeout(() => { if (running) finish(performance.now()); }, SECONDS * 1000);
  next();
});
