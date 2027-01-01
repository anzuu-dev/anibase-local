(() => {
    'use strict';
    const video = document.getElementById('librarySourcePlayer');
    const token = document.querySelector('meta[name="action-token"]')?.content;
    if (!video || !token) return;

    let played = false;
    let lastSave = -Infinity;
    let lastPosition = -1;

    function resume() {
        const seconds = Number(video.dataset.resume);
        if (Number.isFinite(seconds) && seconds > 0 && seconds < video.duration) {
            video.currentTime = seconds;
        }
    }

    function save(force, ended = false) {
        if (!played || !Number.isFinite(video.duration) || video.duration <= 0) return;
        const now = performance.now();
        const seconds = video.currentTime;
        if (!force && now - lastSave < 5000) return;
        if (!ended && Math.abs(seconds - lastPosition) < 0.2) return;
        lastSave = now;
        lastPosition = seconds;
        fetch(video.dataset.progressUrl, {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-AniBase-Action-Token': token},
            body: JSON.stringify({seconds, duration: video.duration, ended}),
            keepalive: true,
        }).then(response => {
            if (!response.ok && lastSave === now) lastPosition = -1;
        }).catch(() => {
            if (lastSave === now) lastPosition = -1;
        });
    }

    if (video.readyState >= HTMLMediaElement.HAVE_METADATA) resume();
    else video.addEventListener('loadedmetadata', resume, {once: true});

    video.addEventListener('playing', () => { played = true; }, {once: true});
    video.addEventListener('timeupdate', () => save(false));
    video.addEventListener('pause', () => save(true, video.ended));
    video.addEventListener('ended', () => save(true, true));
    window.addEventListener('pagehide', () => save(true, video.ended));
})();
