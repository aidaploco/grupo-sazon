// Refreshes the trace every two seconds so it can sit beside the chat. The server renders
// (and escapes) the HTML; this only swaps it in.
(function () {
  const root = document.querySelector("[data-fragment]");
  const box = document.getElementById("turns");
  const live = document.getElementById("live");
  if (!root || !box || !live) return;
  async function refresh() {
    if (!live.checked) return;
    try {
      const res = await fetch(root.dataset.fragment, { headers: { Accept: "text/html" } });
      if (res.ok) {
        const html = await res.text();
        if (html !== box.dataset.last) { box.innerHTML = html; box.dataset.last = html; }
      }
    } catch (_) { /* offline for a moment: try again next tick */ }
  }
  setInterval(refresh, 2000);
})();
