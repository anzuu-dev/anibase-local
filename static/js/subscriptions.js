(() => {
    const root = document.querySelector('[data-subscription-detail]');
    if (!root) return;

    const dialog = root.querySelector('dialog');
    const open = root.querySelector('[data-subscription-open]');
    const label = root.querySelector('[data-subscription-label]');
    const subject = dialog.querySelector('#subscriptionTitle');
    const pageTitle = subject.textContent;
    const season = dialog.querySelector('[data-subscription-season]');
    const meter = dialog.querySelector('[data-subscription-meter]');
    const message = dialog.querySelector('[data-subscription-message]');
    const messageText = message.querySelector('[data-subscription-message-text]');
    const warning = message.querySelector('[data-subscription-warning]');
    const settings = dialog.querySelector('[data-subscription-settings]');
    const manage = dialog.querySelector('[data-subscription-manage]');
    const setup = dialog.querySelector('[data-subscription-setup]');
    const search = dialog.querySelector('[data-subscription-search]');
    const choice = dialog.querySelector('[data-subscription-choice]');
    const progress = dialog.querySelector('[data-subscription-progress]');
    const play = dialog.querySelector('[data-subscription-play]');
    const remove = dialog.querySelector('[data-subscription-remove]');
    const actions = dialog.querySelector('[data-subscription-actions]');
    const confirmation = dialog.querySelector('[data-subscription-confirm]');
    const cancel = dialog.querySelector('[data-subscription-cancel]');
    const stop = dialog.querySelector('[data-subscription-stop]');
    let lastData;
    let state = 'idle';
    let candidates = [];
    let busy = false;
    let poll;
    let pendingSince = 0;
    let setupInitialized = false;
    let setupState = '';
    let syncSource;

    async function post(action, payload = {}) {
        let response, data;
        try {
            response = await fetch(root.dataset[action + 'Url'], {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Action-Token': root.dataset.actionToken },
                body: JSON.stringify({ detail: root.dataset.subscriptionDetail, ...payload }),
            });
            data = await response.json();
        } catch {
            throw new Error('Could not reach AniBase. Check your connection and try again.');
        }
        if (!response.ok || !data.ok) {
            const error = new Error(data.message || 'Could not contact Automatic Downloads.');
            error.code = data.error;
            throw error;
        }
        return data;
    }

    function announce(text, error = false) {
        message.setAttribute('role', error ? 'alert' : 'status');
        warning.toggleAttribute('hidden', !error);
        if (messageText.textContent !== text) messageText.textContent = text;
    }

    function watchTransfer(retryDelay = 0) {
        if (!dialog.open || document.hidden || !confirmation.hidden) return;
        const pending = state === 'adding' || state === 'removing';
        if (!pending && state !== 'active') return;
        const stage = lastData?.import_status?.state;
        const transfer = ['queued', 'downloading', 'importing', 'indexing', 'blocked'].includes(stage);
        const delay = retryDelay || (pending && Date.now() - pendingSince < 30000 ? 2000 : transfer ? 8000 : 20000);
        window.clearTimeout(poll);
        const timer = window.setTimeout(async () => {
            const current = () => timer === poll && !busy && dialog.open && !document.hidden && confirmation.hidden;
            if (!current()) return;
            try {
                const next = await post('status', { include_import: true });
                if (!current()) return;
                if (!pending && message.getAttribute('role') !== 'alert'
                        && JSON.stringify(next) === JSON.stringify(lastData)) {
                    watchTransfer();
                    return;
                }
                render(next);
            } catch (error) {
                if (!current()) return;
                announce(error.message, true);
                if (error.code !== 'invalid_detail_choice') watchTransfer(Math.min(60000, delay * 2));
            }
        }, delay);
        poll = timer;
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
                : 'Set up once to download new episodes as they’re released.';
        announce(paths.length ? data.message || fallback : 'Add an anime library folder in Settings to continue.',
            retry || (setupState === 'paused' && Boolean(data.message)));
    }

    function render(data) {
        const startedWaiting = data.import_status?.state === 'waiting' && lastData?.import_status?.state !== 'waiting';
        if (data.state !== state) pendingSince = Date.now();
        lastData = data;
        window.clearTimeout(poll);
        state = data.state;
        open.dataset.subscribed = String(state === 'active');
        label.textContent = state === 'active' ? 'Subscribed'
            : ['adding', 'removing', 'needs_attention'].includes(state) ? 'Check Subscription' : 'Subscribe';
        subject.textContent = data.title || pageTitle;
        subject.title = subject.textContent;
        season.hidden = !data.season;
        season.textContent = data.season ? `Season ${data.season}` : '';
        meter.hidden = true;
        confirmation.hidden = true;
        actions.hidden = false;
        settings.hidden = true;
        manage.hidden = true;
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
            if (Number.isInteger(imported?.progress_percent)) {
                meter.hidden = false;
                meter.querySelector('progress').value = imported.progress_percent;
                meter.querySelector('span').textContent = imported.progress_percent + '%';
            }
            if (playable?.play_url) {
                play.href = playable.play_url;
                play.textContent = `Play Episode ${playable.episode}`;
                play.hidden = false;
            }
            if (data.feed_issue && ['waiting', 'available'].includes(imported?.state)) {
                manage.hidden = false;
                announce(data.feed_issue === 'rate_limited'
                    ? 'The release source is limiting requests. Sonarr will retry automatically.'
                    : 'The last feed check failed. Your subscription is active and Sonarr will retry.', true);
            } else if (imported?.state === 'available') {
                announce(`Episode ${imported.episode} is ready to play.`);
            } else if (imported?.state === 'downloading') {
                announce(`Downloading episode ${imported.episode}…`);
            } else if (imported?.state === 'paused') {
                announce(`The download for episode ${imported.episode} is paused.`);
            } else if (imported?.state === 'blocked') {
                manage.hidden = false;
                announce(`Episode ${imported.episode} is on hold. AniBase will check again automatically.`, true);
            } else if (imported?.state === 'queued') {
                announce(imported.progress_percent > 0
                    ? `Waiting for episode ${imported.episode} to resume. You can close this window.`
                    : `Episode ${imported.episode} is queued.`);
            } else if (imported?.state === 'importing') {
                announce(`Importing episode ${imported.episode} into your library…`);
            } else if (imported?.state === 'indexing') {
                announce(`Episode ${imported.episode} was imported. Adding it to your library index…`);
            } else if (imported?.state === 'library_unavailable') {
                announce('The library folder is unavailable. Reconnect it and check again.', true);
            } else if (imported?.state === 'unavailable') {
                announce('Could not check your downloads. Try again shortly.', true);
            } else if (Number.isInteger(imported?.next_episode) && Date.parse(imported.airs_at) > Date.now()) {
                const airing = new Date(imported.airs_at).toLocaleString('en-US', {
                    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
                });
                announce(`Subscribed. Sonarr lists episode ${imported.next_episode} for ${airing}. Download starts when a matching release appears.`);
            } else {
                announce('Subscribed. Waiting for a matching release. You can close this window.');
            }
        } else if (state === 'inactive') {
            announce(data.same_season ? 'Unsubscribed. Another subscription still monitors this season.'
                : data.also_monitored ? 'Unsubscribed. Other subscribed seasons are still monitored.'
                : 'Unsubscribed. Existing downloads and library files are kept.');
        } else if (['adding', 'removing'].includes(state) && Date.now() - pendingSince >= 30000) {
            announce('This change is taking longer than expected. Select Check Status to retry.', true);
        } else if (state === 'adding') {
            announce('Preparing your subscription…');
        } else if (state === 'removing') {
            announce('Stopping your subscription…');
        } else if (state === 'needs_attention') {
            announce('Monitoring is off. Select Check Status to try restoring it.', true);
        } else if (state === 'disabled') {
            renderSetup(data);
        } else {
            announce('Looking for a matching series…');
        }
        watchTransfer(startedWaiting ? 5000 : 0);
    }

    function fillSeasons() {
        const series = candidates[Number(choice.elements.series.value)];
        choice.elements.series.title = choice.elements.series.selectedOptions[0].textContent;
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
            announce('No matching series found. Try another title or a TVDB ID.');
            search.elements.query.focus();
            return;
        }
        choice.elements.series.replaceChildren(...rows.map((row, index) =>
            new Option(`${row.title}${row.year ? ` (${row.year})` : ''} · TVDB ${row.tvdb_id}`, index)));
        fillSeasons();
        announce('Confirm the series and season to subscribe.');
        choice.elements.series.focus();
    }

    async function subscribe(payload) {
        const data = await post('subscribe', payload);
        render(data);
        if (data.state === 'active' && dialog.open) {
            render(await post('status', { include_import: true }));
        }
    }

    async function lookup(query = '') {
        announce('Looking for a matching series…');
        const result = await post('lookup', { query });
        if (!dialog.open) return;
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
        poll = undefined;
        busy = true;
        dialog.setAttribute('aria-busy', 'true');
        const controls = [...dialog.querySelectorAll('input, select, button:not([aria-label="Close"])')];
        controls.forEach(control => { control.disabled = true; });
        try {
            await action();
        } catch (error) {
            if (['missing_companions', 'invalid_companion_bundle'].includes(error.code)) {
                state = 'unavailable';
                search.hidden = true;
                choice.hidden = true;
                setup.hidden = true;
            }
            announce(error.message, true);
            meter.hidden = true;
            confirmation.hidden = true;
            actions.hidden = false;
            progress.hidden = false;
            if (error.code !== 'invalid_detail_choice') watchTransfer(5000);
            if (!['adding', 'removing', 'active', 'disabled', 'unavailable'].includes(state)) search.hidden = false;
        } finally {
            dialog.removeAttribute('aria-busy');
            controls.forEach(control => { control.disabled = false; });
            syncSource?.();
            busy = false;
            if (dialog.open) {
                if (!choice.hidden) choice.elements.series.focus();
                else if (!search.hidden && candidates.length === 0) search.elements.query.focus();
            }
        }
    }

    open.addEventListener('click', () => {
        if (!dialog.open) dialog.showModal();
        run(refreshSetup);
    });
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        window.clearTimeout(poll);
        poll = undefined;
        if (!confirmation.hidden) render(lastData);
        open.focus({ preventScroll: true });
    });
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && !busy) watchTransfer(250);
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
    remove.addEventListener('click', () => {
        window.clearTimeout(poll);
        poll = undefined;
        actions.hidden = true;
        confirmation.hidden = false;
        meter.hidden = true;
        announce('Stop following this season? Existing downloads and library files will be kept.');
        cancel.focus();
    });
    cancel.addEventListener('click', () => {
        render(lastData);
        remove.focus();
    });
    stop.addEventListener('click', () => run(async () => {
        announce('Stopping your subscription…');
        render(await post('unsubscribe'));
        dialog.querySelector('.subscription-dialog-close').focus();
    }));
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
