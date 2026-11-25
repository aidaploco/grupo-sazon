// The candidate chat. All text goes in with textContent, never innerHTML.
(function () {
  const root = document.querySelector("main.chat");
  const log = document.getElementById("log");
  const form = document.getElementById("form");
  const input = document.getElementById("text");
  const typing = document.getElementById("typing");
  const ended = document.getElementById("ended");
  const error = document.getElementById("error");
  const send = form.querySelector("button");
  const url = `/c/${root.dataset.conversation}/message`;

  function add(kind, text) {
    const li = document.createElement("li");
    li.className = "bubble " + kind;
    li.textContent = text;
    log.appendChild(li);
    li.scrollIntoView({ block: "end" });
  }
  function busy(on) {
    input.disabled = on; send.disabled = on; typing.hidden = !on;
    if (!on && !form.hidden) input.focus();
  }
  function finish() { form.hidden = true; ended.hidden = false; }
  log.lastElementChild && log.lastElementChild.scrollIntoView({ block: "end" });

  let pending = null; // the unsent text and its id, kept so a retry reuses the same id
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    if (!pending) {
      const text = input.value.trim();
      if (!text) return;
      pending = { text, client_id: crypto.randomUUID() };
      add("me", text);
      input.value = "";
    }
    busy(true);
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(pending),
      });
      if (!res.ok) throw new Error(String(res.status));
      const data = await res.json();
      pending = null;
      if (data.reply) add("agent", data.reply);
      if (data.done) finish();
    } catch (_) {
      // Network or server trouble: the same message and id can be sent again safely.
      error.textContent = "No se pudo enviar. Pulsa Enviar para reintentar.";
      error.hidden = false;
    } finally {
      busy(false);
    }
  });
})();
