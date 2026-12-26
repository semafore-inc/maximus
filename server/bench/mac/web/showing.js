// Tells the local server once a second whether this page can be seen.
const tab = crypto.randomUUID();

function say(visible) {
  const body = JSON.stringify({ tab, page: location.pathname, visible });
  fetch("/showing", { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true }).catch(() => {});
}

const now = () => say(document.visibilityState === "visible");
document.addEventListener("visibilitychange", now);
addEventListener("pageshow", now);
addEventListener("pagehide", () => say(false));
setInterval(() => document.visibilityState === "visible" && say(true), 1000);
