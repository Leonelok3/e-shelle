(() => {
  if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) return;

  for (const activity of document.querySelectorAll("[data-german-listening]")) {
    const play = activity.querySelector("[data-listening-play]");
    const status = activity.querySelector("[data-listening-status]");
    const text = activity.querySelector("[data-listening-text]").textContent;
    play.hidden = false;

    play.addEventListener("click", () => {
      window.speechSynthesis.cancel();
      const reading = new SpeechSynthesisUtterance(text);
      reading.lang = "de-DE";
      const voices = window.speechSynthesis.getVoices();
      const germanVoice = voices.find((voice) => voice.localService && /^de[-_]/i.test(voice.lang));
      if (germanVoice) reading.voice = germanVoice;
      reading.onstart = () => {
        status.textContent = "Lecture en cours…";
      };
      reading.onend = () => {
        status.textContent = "";
      };
      reading.onerror = (event) => {
        status.textContent = ["canceled", "interrupted"].includes(event.error)
          ? ""
          : "La lecture est indisponible. Ouvre la transcription.";
      };
      window.speechSynthesis.speak(reading);
    });
  }
})();
