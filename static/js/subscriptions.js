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
    let dialogRevision = 0;
    let readRequest;
    let statusRequired = false;
    let progressAction = 'status';

    async function change(action, payload) {
        const signal = AbortSignal.timeout(28000);
        try {
            return await post(action, payload, signal);
        } catch (error) {
            if (!signal.aborted && typeof error.code === 'string') throw error;
            statusRequired = true;
            throw new Error('Could not confirm the change. Select Check Status before trying again.');
        }
    }

    async function post(action, payload = {}, signal) {
        let response, data;
        try {
            response = await fetch(root.dataset[action + 'Url'], {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Action-Token': root.dataset.actionToken },
                body: JSON.stringify({ detail: root.dataset.subscriptionDetail, ...payload }),
                signal,
            });
            data = await response.json();
        } catch (error) {
            if (signal?.aborted) throw error;
            throw new Error('Could not reach AniBase. Check your connection and try again.');
        }
        if (!response.ok || !data.ok) {
            const error = new Error(data.message || 'Could not contact Automatic Downloads.');
            error.code = data.error;
            throw error;
        }
        return data;
    }

    function stopPolling() {
        window.clearTimeout(poll);
        poll = undefined;
        readRequest?.abort();
    }

    async function read(action, payload) {
        readRequest?.abort();
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(new DOMException(
            'Automatic Downloads took too long to respond. Check again shortly.', 'TimeoutError'
        )), 28000);
        readRequest = controller;
        try {
            return await post(action, payload, controller.signal);
        } finally {
            window.clearTimeout(timeout);
            if (readRequest === controller) readRequest = undefined;
        }
    }

    function announce(text, error = false) {
        message.setAttribute('role', error ? 'alert' : 'status');
        warning.toggleAttribute('hidden', !error);
        if (messageText.textContent !== text) messageText.textContent = text;
    }

    function watchTransfer(retryDelay = 0) {
        if (statusRequired || !dialog.open || document.hidden || !confirmation.hidden) return;
        const pending = state === 'adding' || state === 'removing';
        if (!pending && state !== 'active') return;
        const stage = lastData?.import_status?.state;
        const transfer = ['queued', 'downloading', 'importing', 'indexing', 'blocked', 'paused'].includes(stage);
        const delay = retryDelay || (pending && Date.now() - pendingSince < 30000 ? 2000 : transfer ? 8000 : 20000);
        window.clearTimeout(poll);
        const timer = window.setTimeout(async () => {
            const current = () => timer === poll && !busy && dialog.open && !document.hidden && confirmation.hidden;
            if (!current()) return;
            try {
                const next = await read('status', { include_import: true });
                if (!current()) return;
                if (!pending && message.getAttribute('role') !== 'alert'
                        && JSON.stringify(next) === JSON.stringify(lastData)) {
                    watchTransfer();
                    return;
                }
                render(next);
            } catch (error) {
                if (!current() || error.name === 'AbortError') return;
                if (error.code === 'subscription_read_busy') {
                    watchTransfer(2000);
                    return;
                }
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
        progress.hidden = !['active', 'adding', 'removing', 'needs_attention', 'inactive', 'idle'].includes(state);
        progressAction = ['adding', 'removing', 'needs_attention', 'inactive', 'idle'].includes(state) ? state : 'status';
        progress.textContent = state === 'removing' ? 'Retry Unsubscribe'
            : state === 'inactive' ? 'Resubscribe'
            : ['adding', 'needs_attention'].includes(state) ? 'Retry Subscribe'
                : state === 'idle' ? 'Subscribe' : 'Check Status';
        remove.hidden = !['active', 'adding', 'needs_attention'].includes(state);
        play.hidden = true;
        play.removeAttribute('href');
        search.hidden = true;
        choice.hidden = true;
        if (state === 'active') {
            const imported = data.import_status;
            const queuedWarning = imported?.queue_warning;
            const statusMessage = (text, error = false) => {
                if (queuedWarning) {
                    const issue = queuedWarning.reason === 'import_blocked' ? 'could not be imported' : 'needs download attention';
                    announce(`${text} Episode ${queuedWarning.episode} ${issue}.`, true);
                } else {
                    announce(text, error);
                }
            };
            if (queuedWarning) manage.hidden = false;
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
            if (data.feed_issue && ['waiting', 'available', 'unavailable'].includes(imported?.state)) {
                manage.hidden = false;
                const messages = {
                    rate_limited: 'The release source is limiting requests. Sonarr will retry automatically.',
                    matching_failed: 'AniBase could not check releases against your Sonarr subscriptions. Sonarr will retry automatically.',
                    unavailable: 'Could not read the release feed. Check your connection or review the release source in Settings.',
                };
                statusMessage(messages[data.feed_issue] || messages.unavailable, true);
            } else if (imported?.state === 'available') {
                statusMessage(`Episode ${imported.episode} is ready to play.`);
            } else if (imported?.state === 'downloading') {
                statusMessage(`Downloading episode ${imported.episode}…`);
            } else if (imported?.state === 'paused') {
                statusMessage(`The download for episode ${imported.episode} is paused.`);
            } else if (imported?.state === 'blocked') {
                manage.hidden = false;
                const recovery = {
                    import_blocked: 'Sonarr could not import it. Check that the library folder is available and has free space.',
                    download_failed: 'The download failed. Check Automatic Downloads in Settings.',
                    download_warning: 'The download needs attention. Check Automatic Downloads in Settings.',
                };
                statusMessage(`Episode ${imported.episode} is on hold. ${recovery[imported.reason] || 'AniBase will check again automatically.'}`, true);
            } else if (imported?.state === 'queued') {
                statusMessage(imported.reason === 'transfer_waiting' || imported.progress_percent > 0
                    ? `Waiting for the download of episode ${imported.episode} to resume. You can close this window.`
                    : `Episode ${imported.episode} is queued.`);
            } else if (imported?.state === 'importing') {
                statusMessage(`Importing episode ${imported.episode} into your library…`);
            } else if (imported?.state === 'indexing') {
                statusMessage(`Episode ${imported.episode} was imported. Adding it to your library index…`);
            } else if (imported?.state === 'library_mismatch') {
                manage.hidden = false;
                announce('This series uses a different library. Select its original folder in Automatic Downloads to resume new episodes.', true);
            } else if (imported?.state === 'library_unavailable') {
                settings.hidden = false;
                announce('The library folder is unavailable. Reconnect it and check again.', true);
            } else if (imported?.state === 'unavailable') {
                manage.hidden = false;
                announce('Could not check your downloads. Try again shortly.', true);
            } else if (Number.isInteger(imported?.aired_episode)) {
                announce(`Episode ${imported.aired_episode} aired. Sonarr is waiting for a matching release in your feed.`);
            } else if (Number.isInteger(imported?.next_episode) && Date.parse(imported.airs_at) > Date.now()) {
                const airing = new Date(imported.airs_at).toLocaleString('en-US', {
                    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
                });
                announce(`Subscribed. Sonarr lists episode ${imported.next_episode} for ${airing}. Download starts when a matching release appears.`);
            } else {
                announce('Subscribed. Waiting for a matching release. You can close this window.');
            }
        } else if (state === 'inactive') {
            search.hidden = false;
            announce(data.same_season ? 'Unsubscribed. Another subscription still monitors this season.'
                : data.also_monitored ? 'Unsubscribed. Other subscribed seasons are still monitored.'
                : 'Unsubscribed. Existing downloads and library files are kept.');
        } else if (['adding', 'removing'].includes(state) && Date.now() - pendingSince >= 30000) {
            announce(`This change is taking longer than expected. Select ${progress.textContent} to try again.`, true);
        } else if (state === 'adding') {
            announce('Preparing your subscription…');
        } else if (state === 'removing') {
            announce('Stopping your subscription…');
        } else if (state === 'needs_attention') {
            announce('Monitoring is off. Select Retry Subscribe to try restoring it.', true);
        } else if (state === 'disabled') {
            renderSetup(data);
        } else {
            announce(state === 'idle' ? 'Choose Subscribe to look up the series.' : 'Check the subscription status to continue.');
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

    async function subscribe(payload, current) {
        const data = await change('subscribe', payload);
        if (!current()) return;
        render(data);
        if (data.state === 'active') {
            await checkStatus(current);
        }
    }

    async function lookup(query, current) {
        announce('Looking for a matching series…');
        const result = await read('lookup', { query });
        if (!current()) return;
        if (result.resolved && !query) {
            const [tvdb, season] = result.resolved;
            return subscribe({ choice: result.candidates.find(row => row.tvdb_id === tvdb).choice, season }, current);
        }
        if (result.saved && !query) return subscribe({}, current);
        showChoices(result.candidates);
    }

    async function checkStatus(current) {
        const data = await read('status', { include_import: true });
        if (!current()) return;
        statusRequired = false;
        render(data);
        return data;
    }

    async function refreshSetup(current, attempts = 40, subscribeWhenReady = !statusRequired) {
        const data = await checkStatus(current);
        if (!data) return;
        if (data.state === 'idle' && subscribeWhenReady) {
            await lookup('', current);
        } else if (data.state === 'disabled' && ['setting_up', 'starting', 'pausing'].includes(setupState)) {
            if (attempts > 0) {
                poll = window.setTimeout(() => {
                    if (current()) run(next => refreshSetup(next, attempts - 1, subscribeWhenReady));
                }, 1500);
            } else {
                announce('Setup is still running. Check its status to continue.');
                progress.hidden = false;
            }
        }
    }

    async function run(action) {
        if (busy) return;
        stopPolling();
        const revision = dialogRevision;
        const current = () => dialog.open && revision === dialogRevision;
        busy = true;
        dialog.setAttribute('aria-busy', 'true');
        const controls = [...dialog.querySelectorAll('input, select, button:not([aria-label="Close"])')];
        controls.forEach(control => { control.disabled = true; });
        try {
            await action(current);
        } catch (error) {
            if (!current() || error.name === 'AbortError') return;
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
            progressAction = 'status';
            progress.textContent = 'Check Status';
            if (statusRequired) {
                stopPolling();
                remove.hidden = true;
                search.hidden = true;
                choice.hidden = true;
                setup.hidden = true;
                return;
            }
            if (typeof error.code === 'string'
                    && (error.code.startsWith('sonarr_') || error.code === 'subscription_conflict')) manage.hidden = false;
            if (error.code !== 'invalid_detail_choice') watchTransfer(error.code === 'subscription_read_busy' ? 2000 : 5000);
            if (['idle', 'inactive'].includes(lastData?.state) && state !== 'unavailable') search.hidden = false;
        } finally {
            dialog.removeAttribute('aria-busy');
            controls.forEach(control => { control.disabled = false; });
            syncSource?.();
            busy = false;
            if (dialog.open && !current()) {
                run(checkStatus);
            } else if (current()) {
                if (!choice.hidden) choice.elements.series.focus();
                else if (!search.hidden && candidates.length === 0) search.elements.query.focus();
            }
        }
    }

    open.addEventListener('click', () => {
        if (dialog.open) return;
        dialogRevision += 1;
        dialog.showModal();
        announce('Checking subscription…');
        const subscribeWhenReady = !statusRequired && ['idle', 'disabled'].includes(state);
        run(current => refreshSetup(current, 40, subscribeWhenReady));
    });
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        stopPolling();
        if (!confirmation.hidden) render(lastData);
        open.focus({ preventScroll: true });
    });
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && !busy) watchTransfer(250);
    });
    search.addEventListener('submit', event => {
        event.preventDefault();
        run(current => lookup(search.elements.query.value.trim(), current));
    });
    setup.addEventListener('submit', event => {
        event.preventDefault();
        const payload = window.AniBaseRssSources.payload(setup);
        run(async current => {
            const action = ['error', 'incomplete'].includes(setupState) ? 'retry' : 'enable';
            await change(action, payload);
            if (!current()) return;
            announce('Setting up Automatic Downloads…');
            await refreshSetup(current);
        });
    });
    setup.querySelector('[data-subscription-browse]').addEventListener('click', () => run(async current => {
        const { path } = await post('folder');
        if (path && current()) {
            setup.elements.working_path.value = path;
            setup.elements.working_path.title = path;
        }
    }));
    choice.elements.series.addEventListener('change', fillSeasons);
    choice.addEventListener('submit', event => {
        event.preventDefault();
        run(current => subscribe({ choice: candidates[Number(choice.elements.series.value)].choice,
            season: Number(choice.elements.season.value) }, current));
    });
    remove.addEventListener('click', () => {
        stopPolling();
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
    stop.addEventListener('click', () => run(async current => {
        announce('Stopping your subscription…');
        const data = await change('unsubscribe');
        if (!current()) return;
        render(data);
        dialog.querySelector('.subscription-dialog-close').focus();
    }));
    progress.addEventListener('click', () => run(async current => {
        const requestedAction = progressAction;
        if (statusRequired || state === 'disabled') return refreshSetup(current, 40, false);
        const data = await checkStatus(current);
        if (requestedAction === 'status' || data?.state !== requestedAction) return;
        if (requestedAction === 'removing') {
            const next = await change('unsubscribe');
            if (current()) render(next);
        } else if (['adding', 'needs_attention'].includes(requestedAction)) {
            await subscribe({}, current);
        } else if (['idle', 'inactive'].includes(requestedAction)) {
            await lookup('', current);
        }
    }));

    open.disabled = false;
    read('status').then(data => {
        if (dialogRevision === 0) render(data);
    }).catch(() => {});
})();
