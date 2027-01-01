(() => {
    const root = document.querySelector('[data-subscription-detail]');
    if (!root) return;

    const dialog = root.querySelector('dialog');
    const open = root.querySelector('[data-subscription-open]');
    const label = root.querySelector('[data-subscription-label]');
    const message = dialog.querySelector('[data-subscription-message]');
    const messageText = message.querySelector('[data-subscription-message-text]');
    const warning = message.querySelector('[data-subscription-warning]');
    const settings = dialog.querySelector('[data-subscription-settings]');
    const setup = dialog.querySelector('[data-subscription-setup]');
    const search = dialog.querySelector('[data-subscription-search]');
    const choice = dialog.querySelector('[data-subscription-choice]');
    const progress = dialog.querySelector('[data-subscription-progress]');
    const play = dialog.querySelector('[data-subscription-play]');
    const remove = dialog.querySelector('[data-subscription-remove]');
    let state = 'idle';
    let candidates = [];
    let busy = false;
    let poll;
    let setupInitialized = false;
    let setupState = '';
    let syncSource;

    async function post(action, payload = {}) {
        const response = await fetch(root.dataset[action + 'Url'], {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-Action-Token': root.dataset.actionToken },
            body: JSON.stringify({ detail: root.dataset.subscriptionDetail, ...payload }),
        });
        const data = await response.json();
        if (!response.ok || !data.ok) {
            if (['missing_companions', 'invalid_companion_bundle'].includes(data.error)) {
                state = 'unavailable';
                search.hidden = true;
                setup.hidden = true;
            }
            throw new Error(data.message || 'Could not contact Automatic Downloads.');
        }
        return data;
    }

    function announce(text, error = false) {
        message.setAttribute('role', error ? 'alert' : 'status');
        warning.hidden = !error;
        messageText.textContent = text;
    }

    function renderSetup(data) {
        const { library_paths: paths, setup: configuration } = data;
        setupState = configuration.state;
        const inProgress = ['setting_up', 'starting', 'pausing'].includes(setupState);
        if (!setupInitialized && dialog.open) {
            setupInitialized = true;
            setup.elements.library_path.replaceChildren(new Option('Choose a library folder', ''),
                ...paths.map(path => new Option(path, path)));
            syncSource = window.AniBaseRssSources.init(setup, configuration);
        }
        if (setupInitialized) window.AniBaseRssSources.update(setup, configuration);
        const retry = ['error', 'incomplete'].includes(setupState);
        setup.querySelector('[type="submit"]').textContent = retry ? 'Retry & Subscribe'
            : setupState === 'paused' ? 'Resume & Subscribe' : 'Enable & Subscribe';
        settings.hidden = paths.length > 0;
        setup.hidden = inProgress || !paths.length;
        const fallback = inProgress ? 'Preparing Automatic Downloads…'
            : setupState === 'paused' ? 'Resume downloads to subscribe to this anime.'
                : 'Set up downloads once to follow new episodes.';
        announce(paths.length ? data.message || fallback : 'Add an anime library folder in Settings to continue.',
            retry || (setupState === 'paused' && Boolean(data.message)));
    }

    function render(data) {
        state = data.state;
        label.textContent = state === 'active' ? 'Subscribed'
            : ['adding', 'removing', 'needs_attention'].includes(state) ? 'Check Subscription' : 'Subscribe';
        const scope = data.title ? `${data.title} · Season ${data.season}` : '';
        settings.hidden = true;
        setup.hidden = true;
        progress.hidden = !['active', 'adding', 'removing', 'needs_attention'].includes(state);
        remove.hidden = !['active', 'adding', 'needs_attention'].includes(state);
        play.hidden = true;
        play.removeAttribute('href');
        search.hidden = true;
        choice.hidden = true;
        if (state === 'active') {
            const imported = data.import_status;
            const playable = imported?.state === 'available' ? imported : imported?.latest_available;
            if (playable?.play_url) {
                play.href = playable.play_url;
                play.textContent = `Play Episode ${playable.episode}`;
                play.hidden = false;
            }
            if (imported?.state === 'available') {
                announce(`Episode ${imported.episode} is ready to play.`);
            } else if (imported?.state === 'queued') {
                announce(`Episode ${imported.episode} is in the Sonarr download queue.`);
            } else if (imported?.state === 'importing') {
                announce(`Waiting for Sonarr to import episode ${imported.episode}.`);
            } else if (imported?.state === 'library_unavailable') {
                announce('The library folder is unavailable. Reconnect it and check again.', true);
            } else if (imported?.state === 'unavailable') {
                announce('Could not check the Sonarr import. Try again shortly.', true);
            } else {
                announce(`Sonarr is monitoring future episodes of ${scope}.`);
            }
        } else if (state === 'inactive') {
            announce(data.same_season ? 'Unsubscribed. Another subscription still monitors this season.'
                : data.also_monitored ? 'Unsubscribed. Other subscribed seasons are still monitored.'
                : 'Unsubscribed. Existing downloads and library files are kept.');
        } else if (state === 'adding') {
            announce(`Waiting for Sonarr to finish preparing ${scope}.`);
        } else if (state === 'removing') {
            announce(`Waiting for Sonarr to stop monitoring ${scope}.`);
        } else if (state === 'needs_attention') {
            announce(`Sonarr has not confirmed monitoring for ${scope}. Check the subscription to repair it.`);
        } else if (state === 'disabled') {
            renderSetup(data);
        }
    }

    function fillSeasons() {
        const series = candidates[Number(choice.elements.series.value)];
        choice.elements.season.replaceChildren(...series.seasons.map(number => new Option(`Season ${number}`, number)));
        if (series.suggested_season !== null) {
            choice.elements.season.value = String(series.suggested_season);
        } else if (series.seasons.length > 1) {
            const placeholder = new Option('Choose the season', '', true, true);
            placeholder.disabled = true;
            choice.elements.season.prepend(placeholder);
            choice.elements.season.value = '';
        }
    }

    function showChoices(rows) {
        candidates = rows;
        search.hidden = false;
        choice.hidden = !rows.length;
        if (!rows.length) {
            announce('No matching series. Try another title or enter tvdb: followed by the series ID.');
            search.elements.query.focus();
            return;
        }
        choice.elements.series.replaceChildren(...rows.map((row, index) =>
            new Option(`${row.title}${row.year ? ` (${row.year})` : ''} · TVDB ${row.tvdb_id}`, index)));
        fillSeasons();
        announce('Confirm the series and season to subscribe.');
        choice.elements.series.focus();
    }

    async function subscribe(payload, attempts = 5) {
        const data = await post('subscribe', payload);
        render(data);
        if (data.state === 'active' && dialog.open) {
            render(await post('status', { include_import: true }));
        }
        if (data.state === 'adding' && attempts > 0 && dialog.open) {
            poll = window.setTimeout(() => run(() => subscribe({}, attempts - 1)), 1300);
        }
    }

    async function lookup(query = '') {
        const result = await post('lookup', { query });
        if (result.resolved && !query) {
            const [tvdb, season] = result.resolved;
            return subscribe({ choice: result.candidates.find(row => row.tvdb_id === tvdb).choice, season });
        }
        if (result.saved && !query) return subscribe({});
        showChoices(result.candidates);
    }

    async function refreshSetup(attempts = 40) {
        const current = await post('status', { include_import: true });
        render(current);
        if (!dialog.open) return;
        if (['idle', 'inactive'].includes(current.state)) {
            await lookup();
        } else if (current.state === 'adding') {
            await subscribe({});
        } else if (current.state === 'disabled' && ['setting_up', 'starting', 'pausing'].includes(setupState)) {
            if (attempts > 0) {
                poll = window.setTimeout(() => run(() => refreshSetup(attempts - 1)), 1500);
            } else {
                announce('Setup is still running. Check its status to continue.');
                progress.hidden = false;
            }
        }
    }

    async function run(action) {
        if (busy) return;
        window.clearTimeout(poll);
        busy = true;
        dialog.setAttribute('aria-busy', 'true');
        const controls = [...dialog.querySelectorAll('input, select, button:not([aria-label="Close"])')];
        controls.forEach(control => { control.disabled = true; });
        try {
            await action();
        } catch (error) {
            announce(error.message, true);
            progress.hidden = false;
            if (!['adding', 'removing', 'active', 'disabled', 'unavailable'].includes(state)) search.hidden = false;
        } finally {
            dialog.removeAttribute('aria-busy');
            controls.forEach(control => { control.disabled = false; });
            syncSource?.();
            if (!choice.hidden) choice.elements.series.focus();
            else if (!search.hidden && candidates.length === 0) search.elements.query.focus();
            busy = false;
        }
    }

    open.addEventListener('click', () => {
        if (!dialog.open) dialog.showModal();
        run(refreshSetup);
    });
    dialog.addEventListener('close', () => {
        window.clearTimeout(poll);
        open.focus({ preventScroll: true });
    });
    search.addEventListener('submit', event => {
        event.preventDefault();
        run(() => lookup(search.elements.query.value.trim()));
    });
    setup.addEventListener('submit', event => {
        event.preventDefault();
        const payload = window.AniBaseRssSources.payload(setup);
        run(async () => {
            const action = ['error', 'incomplete'].includes(setupState) ? 'retry' : 'enable';
            await post(action, payload);
            announce('Setting up Automatic Downloads…');
            await refreshSetup();
        });
    });
    setup.querySelector('[data-subscription-browse]').addEventListener('click', () => run(async () => {
        const { path } = await post('folder');
        if (path) {
            setup.elements.working_path.value = path;
            setup.elements.working_path.title = path;
        }
    }));
    choice.elements.series.addEventListener('change', fillSeasons);
    choice.addEventListener('submit', event => {
        event.preventDefault();
        run(() => subscribe({ choice: candidates[Number(choice.elements.series.value)].choice,
            season: Number(choice.elements.season.value) }));
    });
    remove.addEventListener('click', () => run(async () => render(await post('unsubscribe'))));
    progress.addEventListener('click', () => run(async () => {
        if (state === 'disabled') return refreshSetup();
        const current = await post('status', { include_import: true });
        render(current);
        if (current.state === 'removing') render(await post('unsubscribe'));
        else if (['adding', 'needs_attention'].includes(current.state)) await subscribe({});
        else if (current.state === 'idle') await lookup();
    }));

    post('status').then(render).catch(error => announce(error.message, true)).finally(() => { open.disabled = false; });
})();
