/* Shared by Settings and the first-time Subscribe dialog. */
window.AniBaseRssSources = {
    init(form, setup) {
        const selector = form.elements.rss_source;
        const input = form.elements.rss_url;
        const choices = setup.rss?.choices || [{ id: 'custom', label: 'Custom RSS' }];
        selector.replaceChildren(...choices.map(item => new Option(item.label, item.id)));
        selector.value = setup.rss?.selected || 'custom';
        if (!selector.value) selector.value = 'custom';
        input.value = setup.options.rss_url || '';
        form.querySelectorAll('[data-rss-selector]').forEach(node => {
            node.hidden = choices.length < 2;
        });

        function sync() {
            const custom = selector.value === 'custom';
            form.querySelectorAll('[data-rss-custom]').forEach(node => { node.hidden = !custom; });
            input.required = custom;
            input.disabled = !custom;
        }
        selector.addEventListener('change', sync);
        sync();
        return sync;
    },

    payload(form) {
        const values = Object.fromEntries(new FormData(form));
        if (values.rss_source !== 'custom') delete values.rss_url;
        values.legal_notice_accepted = form.elements.legal_notice_accepted.checked;
        return values;
    },
};
