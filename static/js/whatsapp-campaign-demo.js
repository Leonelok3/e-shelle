(() => {
  const waiting = document.getElementById("wa-demo-waiting");
  const deadline = Date.now() + 120_000;

  async function checkInbox() {
    if (Date.now() >= deadline) return;
    try {
      const response = await fetch(waiting.dataset.statusUrl, { cache: "no-store" });
      if (response.redirected || response.status === 403) return;
      if (response.ok) {
        const status = await response.json();
        if (!status.active || status.received) {
          window.location.reload();
          return;
        }
      }
    } catch {
      // The next poll can recover from a temporary connection failure.
    }
    window.setTimeout(checkInbox, 3000);
  }

  if (waiting) window.setTimeout(checkInbox, 3000);
})();
