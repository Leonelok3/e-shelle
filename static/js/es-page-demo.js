document.querySelectorAll("[data-demo-play]").forEach((demo) => {
  const player = demo.querySelector("video");
  const csrfToken = demo.querySelector("[name=csrfmiddlewaretoken]")?.value;
  if (!player || !csrfToken || !globalThis.crypto?.randomUUID) return;

  player.addEventListener("playing", () => {
    fetch(demo.dataset.demoPlay, {
      method: "POST",
      body: new URLSearchParams({ reference: crypto.randomUUID(), csrfmiddlewaretoken: csrfToken }),
      keepalive: true,
    }).catch(() => {});
  }, { once: true });
});
