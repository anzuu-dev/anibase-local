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
    const unconfirmed = new Map();
    const recordsByRow = new WeakMap();
    const recoveryMessage = 'Could not confirm the change. Check Status or Refresh List before trying again.';

    function recordKey(record) {
        return JSON.stringify([record.tvdb_id ?? record.title, record.season]);
    }

    function staleReference(error) {
        return ['stale_saved_subscription', 'invalid_saved_subscription'].includes(error.code);
    }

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
        if (!response.ok || !data.ok) {
            const error = new Error(data.message || 'Could not check subscriptions. Try again.');
            error.code = data.error;
            throw error;
        }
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
            const disabled = !ready || row.dataset.staleReference === 'true' || row.getAttribute('aria-busy') === 'true';
            const pending = unconfirmed.has(row.dataset.subscriptionKey);
            row.querySelector('[data-subscription-check]').disabled = disabled;
            row.querySelector('[data-subscription-retry]').disabled = disabled || changing || pending;
            row.querySelector('[data-subscription-cancel-link]').disabled = disabled || changing || pending;
        }
        confirm.disabled = !ready || changing || !confirmation
            || !confirmation.row.isConnected || unconfirmed.has(recordKey(confirmation.record));
        confirm.textContent = changing ? 'Unsubscribing…' : confirmation?.action || 'Unsubscribe';
    }

    function statusLabel(data) {
        const imported = data.import_status;
        if (data.state === 'disabled') return data.setup_state === 'paused' ? 'Paused' : 'Downloads unavailable';
        if (data.state === 'adding') return 'Subscription pending · Retry Subscribe to continue';
        if (data.state === 'removing') return 'Unsubscribe pending · Retry Unsubscribe to continue';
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
        const record = recordsByRow.get(row);
        if (data.subscription) record.subscription = data.subscription;
        record.phase = data.phase ?? data.state;
        const retry = row.querySelector('[data-subscription-retry]');
        const stop = row.querySelector('[data-subscription-cancel-link]');
        retry.hidden = record.phase !== 'adding' || data.state === 'disabled';
        stop.hidden = record.phase === 'inactive' || data.state === 'idle';
        const action = record.phase === 'removing' ? 'Retry Unsubscribe' : 'Unsubscribe';
        stop.textContent = action;
        stop.setAttribute('aria-label', `${action} from ${record.title}, Season ${record.season}`);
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
        row.dataset.subscriptionKey = recordKey(record);
        recordsByRow.set(row, record);
        row.querySelector('[data-subscription-retry]').setAttribute('aria-label',
            `Retry Subscribe for ${record.title}, ${season}`);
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
        renderRowState(row, record);
        check.addEventListener('click', () => checkStatus(row, record));
        row.querySelector('[data-subscription-retry]').addEventListener('click', () => {
            if (record.phase === 'adding') change('subscribe', row, { ...record });
        });
        stop.addEventListener('click', () => {
            const action = stop.textContent;
            confirmation = { record: { ...record }, row, stop, action };
            confirmTitle.textContent = `${action} from ${record.title}, ${season}?`;
            confirmError.hidden = true;
            dialog.showModal();
            updateControls();
        });
        return row;
    }

    function renderList(data, page) {
        setupState = data.setup_state;
        const rows = data.subscriptions.map(makeRow);
        if (page === 1) list.replaceChildren(...rows);
        else list.append(...rows);
        nextPage = data.next_page;
        more.hidden = !nextPage;
        empty.hidden = list.children.length !== 0;
        updateControls();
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
            const pending = page === 1 ? [...unconfirmed.values()] : [];
            const data = await post('list', { page }, controller.signal);
            if (listRequest !== controller) return;
            renderList(data, page);
            if (unconfirmed.size) {
                announce(recoveryMessage, true);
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
            if (pending.length && setupState === 'configured') {
                const outcomes = await Promise.all(pending.map(async record => {
                    try {
                        const status = await post('status', { subscription: record.subscription }, controller.signal);
                        return status.state !== 'disabled';
                    } catch (error) {
                        return staleReference(error);
                    }
                }));
                if (listRequest !== controller || !outcomes.some(Boolean)) return;
                // The first list may predate the outcome we just confirmed.
                const latest = await post('list', { page: 1 }, controller.signal);
                if (listRequest !== controller) return;
                renderList(latest, 1);
                pending.forEach((record, index) => {
                    if (outcomes[index]) resolveUnconfirmed(record);
                });
                if (!unconfirmed.size && !keepFeedback) announce();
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

    function resolveUnconfirmed(record) {
        const key = recordKey(record);
        if (unconfirmed.get(key) === record) unconfirmed.delete(key);
        updateControls();
    }

    async function checkStatus(row, record) {
        const pending = unconfirmed.get(recordKey(record));
        row.setAttribute('aria-busy', 'true');
        updateControls();
        announce(`Checking ${record.title}…`);
        try {
            const data = await post('status', { subscription: record.subscription }, AbortSignal.timeout(28000));
            if (!row.isConnected) return;
            if (data.state === 'inactive') {
                row.remove();
                empty.hidden = list.children.length !== 0;
                if (pending) resolveUnconfirmed(pending);
                await loadList();
                return;
            }
            renderRowState(row, data);
            if (pending && data.state !== 'disabled') resolveUnconfirmed(pending);
            announce(unconfirmed.size ? recoveryMessage : '', Boolean(unconfirmed.size));
        } catch (error) {
            if (!row.isConnected) return;
            if (staleReference(error)) {
                row.dataset.staleReference = 'true';
                await loadList();
            } else {
                announce(error.message, true);
            }
        } finally {
            row.removeAttribute('aria-busy');
            updateControls();
        }
    }

    async function change(action, row, record) {
        if (changing || setupState !== 'configured' || !row.isConnected || row.dataset.staleReference === 'true'
                || unconfirmed.has(recordKey(record))) return;
        changing = true;
        confirmError.hidden = true;
        updateControls();
        const signal = AbortSignal.timeout(28000);
        try {
            const data = await post(action, { subscription: record.subscription }, signal);
            if (dialog.open) dialog.close();
            if (data.state === 'inactive') {
                announce(data.same_season ? 'Unsubscribed. Another subscription still monitors this season.'
                    : 'Unsubscribed. Downloaded episodes and watch progress are kept.');
                await loadList(1, true);
                refresh.focus();
            } else if (row.isConnected) {
                renderRowState(row, data);
                announce();
            } else {
                await loadList();
            }
        } catch (error) {
            if (signal.aborted || error.code === 'transport') {
                unconfirmed.set(recordKey(record), record);
                if (dialog.open) dialog.close();
                announce(recoveryMessage, true);
                refresh.focus();
            } else if (staleReference(error)) {
                row.dataset.staleReference = 'true';
                if (dialog.open) dialog.close();
                announce('The subscription changed. Review the refreshed list before choosing an action.', true);
                await loadList(1, true);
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
    }

    confirm.addEventListener('click', () => {
        if (confirmation) change('unsubscribe', confirmation.row, confirmation.record);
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
