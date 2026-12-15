(() => {
  const root = document.querySelector('.destination');
  if (!root) return;
  const report = action => {
    if (typeof window.gtag === 'function') {
      window.gtag('event', 'destination_pass', {
        destination: root.classList.contains('destination--germany') ? 'allemagne' : 'canada',
        action, goal: root.dataset.goal || 'general'
      });
    }
  };
  if (root.querySelector('.pass-goals')) report('pricing_view');
  root.addEventListener('click', event => {
    const link = event.target.closest('a[data-pass-action]');
    if (link) report(link.dataset.passAction);
  });
  root.querySelectorAll('form[data-pass-action]').forEach(form => {
    form.addEventListener('submit', () => report(form.dataset.passAction));
  });
  const sample = root.querySelector('[data-sample]');
  if (!sample) return;
  const answer = sample.querySelector('details');
  sample.querySelector('.sample-options').hidden = false;
  const buttons = sample.querySelectorAll('button');
  let tried = false;
  buttons.forEach(button => button.addEventListener('click', () => {
    buttons.forEach(option => option.setAttribute('aria-pressed', String(option === button)));
    answer.open = true;
    answer.querySelector('[role="status"]').textContent =
      button.hasAttribute('data-correct') ? 'Bonne réponse !' : 'Regardez l’indice dans la phrase.';
    if (!tried) report('sample_attempt');
    tried = true;
  }));
})();
