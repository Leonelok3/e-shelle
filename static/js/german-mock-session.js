(() => {
  const form = document.getElementById("de-mock-form");
  if (!form) return;

  const clock = document.getElementById("de-mock-timer");
  const status = document.getElementById("de-mock-status");
  const deadline = Number(form.dataset.deadline) * 1000;
  const workStart = Number(form.dataset.workStart) * 1000;
  const serverOffset = Number(form.dataset.serverNow) * 1000 - Date.now();
  const clockTime = () => Date.now() + serverOffset;
  const recorder = form.querySelector("[data-mock-recorder]");
  const record = recorder?.querySelector("[data-record]");
  let saving = Promise.resolve();
  let debounce;
  let submitting = false;
  let dirty = false;

  function save() {
    if (!dirty || submitting || clockTime() >= deadline) return;
    dirty = false;
    const payload = new FormData(form);
    payload.set("action", "save");
    saving = saving.then(async () => {
      if (submitting) return;
      try {
        const response = await fetch(location.href, {
          method: "POST", body: payload, credentials: "same-origin",
          headers: { Accept: "application/json" },
        });
        if (!response.ok || response.redirected) throw new Error("Save failed");
        status.textContent = "Réponses sauvegardées.";
      } catch {
        dirty = true;
        status.textContent = "Sauvegarde interrompue. Nouvelle tentative dans quelques secondes.";
      }
    });
  }

  form.addEventListener("input", (event) => {
    if (!event.target.name) return;
    dirty = true;
    clearTimeout(debounce);
    debounce = setTimeout(save, 700);
  });
  form.addEventListener("submit", () => {
    submitting = true;
    clearTimeout(debounce);
  });
  const retry = setInterval(save, 12000);

  function updateClock() {
    const now = clockTime();
    const preparing = now < workStart;
    const seconds = Math.max(0, Math.ceil(((preparing ? workStart : deadline) - now) / 1000));
    const elapsed = now >= deadline;
    if (record) record.disabled = preparing || elapsed;
    const minutes = Math.floor(seconds / 60);
    clock.textContent = elapsed ? "Temps écoulé." :
      (preparing ? "Préparation · " : "Temps restant · ") + minutes + ":" + String(seconds % 60).padStart(2, "0");
    if (elapsed) {
      clearInterval(retry);
      clearInterval(ticker);
      if (!submitting) form.requestSubmit();
    }
  }
  const ticker = setInterval(updateClock, 1000);
  updateClock();

  if (!recorder || !("MediaRecorder" in window) || !navigator.mediaDevices?.getUserMedia) return;
  const preview = recorder.querySelector("[data-record-preview]");
  const download = recorder.querySelector("[data-record-download]");
  const recordStatus = recorder.querySelector("[data-record-status]");
  let microphone;
  let capture;
  let localAudio;
  recorder.hidden = false;

  function releaseMicrophone() {
    microphone?.getTracks().forEach((track) => track.stop());
    microphone = undefined;
  }

  record.addEventListener("click", async () => {
    if (capture?.state === "recording") {
      capture.stop();
      return;
    }
    record.disabled = true;
    try {
      microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (clockTime() >= deadline || submitting) {
        releaseMicrophone();
        return;
      }
      capture = new MediaRecorder(microphone);
      const parts = [];
      capture.addEventListener("dataavailable", (event) => {
        if (event.data.size) parts.push(event.data);
      });
      capture.addEventListener("stop", () => {
        releaseMicrophone();
        if (localAudio) URL.revokeObjectURL(localAudio);
        const type = capture.mimeType || "audio/webm";
        localAudio = URL.createObjectURL(new Blob(parts, { type }));
        preview.src = download.href = localAudio;
        download.download = "oral-allemand." + (type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm");
        preview.hidden = download.hidden = false;
        record.textContent = "Nouvel enregistrement";
        recordStatus.textContent = "Enregistrement prêt à écouter.";
      });
      capture.addEventListener("error", () => {
        releaseMicrophone();
        recordStatus.textContent = "L’enregistrement a été interrompu.";
      });
      capture.start();
      record.textContent = "Arrêter l’enregistrement";
      recordStatus.textContent = "Micro actif.";
    } catch {
      releaseMicrophone();
      recordStatus.textContent = "Le micro est indisponible. Tu peux continuer avec ton partenaire.";
    } finally {
      record.disabled = clockTime() >= deadline;
    }
  });
  window.addEventListener("pagehide", () => {
    if (capture?.state === "recording") capture.stop();
    releaseMicrophone();
  });
})();
