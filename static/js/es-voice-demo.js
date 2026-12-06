(() => {
  const speech = window.speechSynthesis;
  if (!speech || !("SpeechSynthesisUtterance" in window)) return;

  const buttons = document.querySelectorAll("[data-voice-demo] [data-demo-speak]");
  let playing = null;

  function localVoice(language) {
    return speech.getVoices().find((voice) => voice.localService && voice.lang.split("-")[0] === language);
  }

  function restore() {
    if (!playing) return;
    const { button, label } = playing;
    playing = null;
    button.textContent = label;
  }

  function stop() {
    if (!playing) return;
    restore();
    speech.cancel();
  }

  function refresh() {
    buttons.forEach((button) => {
      button.hidden = !localVoice(button.parentElement.lang);
    });
  }

  for (const button of buttons) {
    const dialogue = button.parentElement;
    dialogue.addEventListener("toggle", () => {
      if (!dialogue.open && playing?.button === button) stop();
    });
    button.addEventListener("click", () => {
      const wasPlaying = playing?.button === button;
      stop();
      const voice = localVoice(dialogue.lang);
      if (wasPlaying || !voice) return;
      const words = Array.from(dialogue.querySelectorAll("[data-demo-line]"), (line) => line.textContent.trim());
      const utterance = new SpeechSynthesisUtterance(words.join(" "));
      utterance.voice = voice;
      utterance.lang = voice.lang;
      const finish = () => {
        if (playing?.utterance === utterance) restore();
      };
      utterance.onend = finish;
      utterance.onerror = finish;
      playing = { button, label: button.textContent, utterance };
      button.textContent = button.dataset.stop;
      speech.speak(utterance);
    });
  }
  speech.addEventListener("voiceschanged", refresh);
  window.addEventListener("pagehide", stop);
  refresh();
})();
