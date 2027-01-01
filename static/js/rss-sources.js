/* Shared by Settings and the first-time Subscribe dialog. */
window.AniBaseRssSources = {
    init(form, setup) {
        const library = form.elements.library_path;
        const paths = Array.from(library.options, option => option.value).filter(Boolean);
        const saved = setup.options.library_path;
        library.value = paths.includes(saved) ? saved : paths.length === 1 ? paths[0] : '';
        const showLibraryPath = () => { library.title = library.value; };
        library.addEventListener('change', showLibraryPath);
        showLibraryPath();
        form.querySelectorAll('[data-library-choice]').forEach(node => {
            node.hidden = paths.length === 1;
        });
        const destination = form.querySelector('[data-library-destination]');
        if (destination) {
            const showLibrary = () => {
                destination.hidden = !library.value;
                destination.textContent = 'Episodes will be saved in ' + library.value;
            };
            library.addEventListener('change', showLibrary);
            showLibrary();
        }
        form.elements.working_path.value = setup.options.working_path || '';
        const selector = form.elements.rss_source;
        const input = form.elements.rss_url;
        const choices = setup.rss?.choices || [{ id: 'custom', label: 'Custom RSS' }];
        const help = form.querySelector('[data-rss-help]');
        selector.replaceChildren(...choices.map(item => new Option(item.label, item.id)));
        if (setup.rss?.selected === '') {
            const prompt = new Option('Choose a release source', '', true, true);
            prompt.disabled = true;
            selector.prepend(prompt);
        } else {
            selector.value = setup.rss?.selected || 'custom';
            if (!selector.value) selector.value = 'custom';
        }
        input.value = setup.options.rss_url || '';
        input.pattern = '[Hh][Tt][Tt][Pp][Ss]://.+';
        input.title = 'Enter the full torrent RSS link starting with https://';
        form.querySelectorAll('[data-rss-selector]').forEach(node => {
            node.hidden = choices.length < 2;
        });

        function sync() {
            const custom = selector.value === 'custom';
            const selected = choices.find(item => item.id === selector.value);
            selector.title = selector.selectedOptions[0]?.textContent || '';
            if (selected?.preview) {
                const filter = selected.id === 'subsplease-all'
                    ? 'Checks both 1080p and 720p. A single resolution can show more episodes.'
                    : 'Only releases at this resolution will be checked.';
                help.textContent = filter + ' Use only with permission. Coverage and Indonesian subtitles vary.';
            } else if (selector.value === 'auto') {
                help.textContent = 'Automatic can try another approved source during setup.';
            } else {
                help.textContent = custom ? 'One source covers all your subscriptions.'
                    : 'Choose a preset to get started without a feed URL. This choice applies to all subscriptions.';
            }
            form.querySelectorAll('[data-rss-custom]').forEach(node => { node.hidden = !custom; });
            input.required = custom;
            input.disabled = !custom;
        }
        selector.addEventListener('change', sync);
        sync();
        return sync;
    },

    update(form, setup) {
        const accepted = setup.notice_accepted === true;
        const notice = form.elements.legal_notice_accepted;
        const row = form.querySelector('[data-download-notice]');
        if (accepted || row.hidden) notice.checked = accepted;
        row.hidden = accepted;

        const work = form.elements.working_path;
        if (setup.working_locked && setup.options.working_path) {
            work.value = setup.options.working_path;
            work.readOnly = true;
            form.querySelector('[data-work-browse]').hidden = true;
            form.querySelector('[data-working-help]').textContent =
                'AniBase keeps this folder to preserve existing downloads.';
        }
        work.title = work.value;
        if (setup.storage_error) form.querySelector('[data-download-location]').open = true;
    },

    payload(form) {
        const values = Object.fromEntries(new FormData(form));
        if (values.rss_source !== 'custom') delete values.rss_url;
        if (!values.working_path?.trim()) delete values.working_path;
        values.legal_notice_accepted = form.elements.legal_notice_accepted.checked;
        return values;
    },
};
