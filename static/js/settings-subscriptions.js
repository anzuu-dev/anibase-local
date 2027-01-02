(() => {
    const root = document.querySelector('[data-settings-subscriptions]');
    if (!root) return;

    const list = root.querySelector('[data-subscriptions-list]');
    const rowTemplate = root.querySelector('[data-subscriptions-row]');
    const refresh = root.querySelector('[data-subscriptions-refresh]');
    const more = root.querySelector('[data-subscriptions-more]');
    const empty = root.querySelector('[data-subscriptions-empty]');
    const feedback = root.querySelector('[data-subscriptions-feedback]');
    const message = root.querySelector('[data-subscriptions-message]');
    const warning = root.querySelector('[data-subscriptions-warning]');
    const dialog = root.querySelector('dialog');
    const confirm = dialog.querySelector('[data-unsubscribe-confirm]');
    const confirmError = dialog.querySelector('[data-unsubscribe-error]');
    const confirmErrorText = dialog.querySelector('[data-unsubscribe-error-text]');
    const confirmTitle = dialog.querySelector('#downloadUnsubscribeHeading');
    let setupState;
    let nextPage;
    let listRequest;
    let confirmation;
    let changing = false;
    let unconfirmedRemoval;
    const removalStatusMessage = 'Could not confirm the unsubscribe. Check Status or Refresh List before trying again.';

    async function post(action, body, signal) {
        let response, data;
        try {
            response = await fetch(root.dataset[action + 'Url'], {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Action-Token': root.dataset.actionToken },
                body: JSON.stringify(body),
                signal,
            });
            data = await response.json();
        } catch (error) {
            if (signal?.aborted) throw error;
            const unavailable = new Error('Could not reach AniBase. Try again.');
            unavailable.code = 'transport';
            throw unavailable;
        }
        if (!response.ok || !data.ok) throw new Error(data.message || 'Could not check subscriptions. Try again.');
        return data;
    }

    function announce(text = '', isError = false) {
        feedback.setAttribute('role', isError ? 'alert' : 'status');
        warning.hidden = !isError;
        message.textContent = text;
        feedback.hidden = !text;
    }

    function updateControls() {
        const ready = setupState === 'configured';
        for (const row of list.children) {
            const disabled = !ready || row.getAttribute('aria-busy') === 'true';
            row.querySelector('[data-subscription-check]').disabled = disabled;
            row.querySelector('[data-subscription-cancel-link]').disabled = disabled || changing || Boolean(unconfirmedRemoval);
        }
        confirm.disabled = !ready || changing || Boolean(unconfirmedRemoval);
        confirm.textContent = changing ? 'Unsubscribing…' : 'Unsubscribe';
    }

    function statusLabel(data) {
        const imported = data.import_status;
        if (data.state === 'disabled') return data.setup_state === 'paused' ? 'Paused' : 'Downloads unavailable';
        if (data.state === 'adding') return 'Preparing subscription';
        if (data.state === 'removing') return 'Stopping subscription';
        if (data.state === 'needs_attention') return 'Monitoring is off';
        if (data.feed_issue && ['available', 'waiting', 'unavailable'].includes(imported?.state)) {
            const messages = {
                rate_limited: 'Release source is limiting requests',
                matching_failed: 'Could not match the feed against Sonarr subscriptions',
                unavailable: 'Release feed unavailable',
            };
            return messages[data.feed_issue] || messages.unavailable;
        }
        const progress = Number.isInteger(imported?.progress_percent) ? ` · ${imported.progress_percent}%` : '';
        switch (imported?.state) {
            case 'available': return `Episode ${imported.episode} is ready to play`;
            case 'downloading': return `Downloading episode ${imported.episode}${progress}`;
            case 'importing': return `Importing episode ${imported.episode}`;
            case 'indexing': return `Indexing episode ${imported.episode}`;
            case 'queued': return imported.reason === 'transfer_waiting' || imported.progress_percent > 0
                ? `Episode ${imported.episode} waiting to resume${progress}` : `Episode ${imported.episode} queued`;
            case 'paused': return `Episode ${imported.episode} paused${progress}`;
            case 'blocked': return imported.reason === 'import_blocked'
                ? `Episode ${imported.episode} import on hold` : `Episode ${imported.episode} download needs attention`;
            case 'library_mismatch': return 'Select the original library folder to resume downloads';
            case 'library_unavailable': return 'Reconnect the library folder';
            case 'unavailable': return 'Download status unavailable';
            case 'waiting': return Number.isInteger(imported.aired_episode)
                ? `Episode ${imported.aired_episode} aired · Waiting for a matching release`
                : 'Waiting for a matching release';
            default: return setupState === 'paused' ? 'Paused' : 'Subscribed';
        }
    }

    function renderRowState(row, data) {
        const imported = data.import_status;
        const warning = imported?.queue_warning;
        const issue = warning?.reason === 'import_blocked' ? 'import on hold' : 'download needs attention';
        row.querySelector('[data-subscription-current-status]').textContent = warning
            ? `${statusLabel(data)} · Episode ${warning.episode} ${issue}` : statusLabel(data);
        const playable = imported?.state === 'available' ? imported : imported?.latest_available;
        const play = row.querySelector('[data-subscription-play-link]');
        play.hidden = !playable?.play_url;
        if (playable?.play_url) {
            play.href = playable.play_url;
            play.textContent = `Play Episode ${playable.episode}`;
        } else {
            play.removeAttribute('href');
        }
    }

    function makeRow(record) {
        const row = rowTemplate.content.firstElementChild.cloneNode(true);
        const name = row.querySelector('[data-subscription-name]');
        const detail = row.querySelector('[data-subscription-detail-link]');
        const check = row.querySelector('[data-subscription-check]');
        const stop = row.querySelector('[data-subscription-cancel-link]');
        const season = `Season ${record.season}`;
        const title = record.detail_url ? detail : name;
        title.textContent = record.title;
        title.title = record.title;
        if (record.detail_url) {
            detail.href = record.detail_url;
            detail.hidden = false;
            name.hidden = true;
        }
        row.querySelector('[data-subscription-season-label]').textContent = season;
        check.setAttribute('aria-label', `Check Status for ${record.title}, ${season}`);
        stop.setAttribute('aria-label', `Unsubscribe from ${record.title}, ${season}`);
        renderRowState(row, record);
        check.addEventListener('click', () => checkStatus(row, record));
        stop.addEventListener('click', () => {
            confirmation = { record, row, stop };
            confirmTitle.textContent = `Unsubscribe from ${record.title}, ${season}?`;
            confirmError.hidden = true;
            dialog.showModal();
            updateControls();
        });
        return row;
    }

    async function loadList(page = 1, keepFeedback = false) {
        listRequest?.abort();
        const controller = new AbortController();
        listRequest = controller;
        const timeout = window.setTimeout(() => controller.abort(new DOMException('Could not load subscriptions. Try again.', 'TimeoutError')), 28000);
        refresh.disabled = true;
        more.disabled = true;
        list.setAttribute('aria-busy', 'true');
        try {
            const pending = unconfirmedRemoval;
            if (pending) page = 1;
            const status = pending
                ? await post('status', { subscription: pending.subscription }, controller.signal)
                : null;
            const data = await post('list', { page }, controller.signal);
            if (listRequest !== controller) return;
            if (status) verifyRemoval(pending, status);
            setupState = data.setup_state;
            const rows = data.subscriptions.map(makeRow);
            if (page === 1) list.replaceChildren(...rows);
            else list.append(...rows);
            nextPage = data.next_page;
            more.hidden = !nextPage;
            empty.hidden = list.children.length !== 0;
            updateControls();
            if (unconfirmedRemoval) {
                announce(removalStatusMessage, true);
            } else if (!keepFeedback) {
                const guidance = {
                    paused: 'Resume Automatic Downloads to check or change subscriptions.',
                    setting_up: 'Wait for Automatic Downloads setup to finish.',
                    starting: 'Wait for Automatic Downloads to start.',
                    pausing: 'Waiting for Automatic Downloads to pause.',
                };
                announce(list.children.length && setupState !== 'configured'
                    ? guidance[setupState] || 'Check Automatic Downloads setup above.' : '');
            }
        } catch (error) {
            if (listRequest === controller && error.name !== 'AbortError') announce(error.message, true);
        } finally {
            window.clearTimeout(timeout);
            if (listRequest === controller) {
                list.removeAttribute('aria-busy');
                refresh.disabled = false;
                more.disabled = false;
                listRequest = undefined;
            }
        }
    }

    function verifyRemoval(record, data) {
        if (unconfirmedRemoval !== record) return;
        if (data.state === 'disabled') {
            throw new Error('Resume Automatic Downloads, then check the subscription status.');
        }
        unconfirmedRemoval = undefined;
        updateControls();
    }

    async function checkStatus(row, record) {
        const pending = unconfirmedRemoval;
        row.setAttribute('aria-busy', 'true');
        updateControls();
        announce(`Checking ${record.title}…`);
        try {
            const data = await post('status', { subscription: record.subscription }, AbortSignal.timeout(28000));
            if (!row.isConnected) return;
            if (pending === record) verifyRemoval(record, data);
            if (data.state === 'inactive') {
                row.remove();
                empty.hidden = list.children.length !== 0;
                await loadList();
                return;
            }
            renderRowState(row, data);
            if (unconfirmedRemoval) announce(removalStatusMessage, true);
            else announce();
        } catch (error) {
            if (row.isConnected) announce(error.message, true);
        } finally {
            row.removeAttribute('aria-busy');
            updateControls();
        }
    }

    confirm.addEventListener('click', async () => {
        if (!confirmation || changing) return;
        const { record, row } = confirmation;
        changing = true;
        confirmError.hidden = true;
        updateControls();
        try {
            const data = await post('unsubscribe', { subscription: record.subscription }, AbortSignal.timeout(28000));
            if (dialog.open) dialog.close();
            if (data.state === 'removing') {
                if (row.isConnected) renderRowState(row, data);
                announce('Stopping subscription. Refresh the list to check again.');
            } else {
                announce(data.same_season ? 'Unsubscribed. Another subscription still monitors this season.'
                    : 'Unsubscribed. Downloaded episodes and watch progress are kept.');
                await loadList(1, true);
                refresh.focus();
            }
        } catch (error) {
            if (error.name === 'TimeoutError' || error.code === 'transport') {
                unconfirmedRemoval = record;
                if (dialog.open) dialog.close();
                announce(removalStatusMessage, true);
                refresh.focus();
            } else if (dialog.open) {
                confirmErrorText.textContent = error.message;
                confirmError.hidden = false;
            } else {
                announce(error.message, true);
            }
        } finally {
            changing = false;
            updateControls();
        }
    });

    dialog.addEventListener('close', () => {
        if (confirmation?.stop.isConnected) confirmation.stop.focus();
        confirmation = undefined;
    });
    document.addEventListener('anibase:downloads-state', event => {
        if (setupState === event.detail) return;
        setupState = event.detail;
        updateControls();
        loadList();
    });
    refresh.addEventListener('click', () => loadList());
    more.addEventListener('click', () => { if (nextPage) loadList(nextPage); });
    loadList();
})();
