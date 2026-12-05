document.querySelectorAll('[data-profile-translation]').forEach((widget) => {
    const form = widget.closest('form');
    const button = widget.querySelector('button');
    const status = widget.querySelector('[role="status"]');
    const fields = (widget.dataset.fields || 'promo_headline description').split(' ');
    const offer = fields.includes('title');
    const english = widget.dataset.language === 'en';
    const messages = english ? {
        empty: offer ? 'Enter a title or description first.' : 'Enter a headline or description first.',
        filled: 'Clear an English field if you want a new suggestion for it.',
        loading: 'Preparing your English suggestions…',
        ready: 'Review and edit the suggestions before saving.',
        changed: 'The text changed. Request a new suggestion when ready.',
        wait: 'Please wait a few seconds before trying again.',
        unavailable: 'Suggestions are unavailable. Try again or enter your own translation.',
    } : {
        empty: offer ? 'Saisis d’abord un titre ou une description.' : 'Saisis d’abord une accroche ou une description.',
        filled: 'Vide un champ anglais pour y obtenir une nouvelle suggestion.',
        loading: 'Préparation des suggestions en anglais…',
        ready: 'Relis et adapte les suggestions avant d’enregistrer.',
        changed: 'Le texte a changé. Relance la suggestion quand tu es prêt.',
        wait: 'Attends quelques secondes avant de réessayer.',
        unavailable: 'Suggestions indisponibles. Réessaie ou saisis ta propre traduction.',
    };

    function show(message) {
        status.hidden = false;
        status.textContent = message;
    }

    widget.hidden = false;
    button.addEventListener('click', async () => {
        const originals = fields.map((field) => {
            const source = form.elements.namedItem(field);
            const target = form.elements.namedItem(`${field}_en`);
            return {field, source, target, value: source.value.trim()};
        });
        const eligible = originals.filter(({value, target}) => value && !target.value.trim());
        if (!eligible.length) {
            show(originals.some(({value}) => value) ? messages.filled : messages.empty);
            return;
        }

        const payload = new URLSearchParams(eligible.map(({field, value}) => [field, value]));
        button.disabled = true;
        show(messages.loading);
        try {
            const response = await fetch(widget.dataset.profileTranslation, {
                method: 'POST',
                headers: {'X-CSRFToken': form.elements.namedItem('csrfmiddlewaretoken').value},
                body: payload,
            });
            const data = await response.json();
            if (!response.ok) {
                if (data.error === 'too_long') {
                    const {source} = eligible.find(({field}) => field === data.field);
                    const label = source.labels[0].textContent.trim();
                    show(english ? `${label} must be ${data.limit} characters or fewer.`
                        : `${label} doit contenir au maximum ${data.limit} caractères.`);
                } else {
                    show(messages[data.error] || messages.unavailable);
                }
                return;
            }

            let applied = false;
            for (const {field, source, target, value} of eligible) {
                if (source.value.trim() === value && !target.value.trim()) {
                    target.value = data.suggestions[`${field}_en`];
                    applied = true;
                }
            }
            show(applied ? messages.ready : messages.changed);
        } catch {
            show(messages.unavailable);
        } finally {
            button.disabled = false;
        }
    });
});
