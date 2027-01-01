"""Conservative filename candidates for files in mixed directories."""

import os
import re
import unicodedata
from collections import defaultdict

from anibase.media import parse_episode_identity

# Require an explicit separator or season/episode tag. Bare numbers are
# ambiguous with years and titles, and stay available for manual review.
_MARKER = re.compile(
    r'(?i)(?:\s+-\s+|[ ._-]+S\d{1,3}E|\s+EP(?:ISODE)?[ ._-]*)'
    r'(?P<number>\d+(?:\.\d+)?)(?:v\d+)?(?=[\s.\[\(]|$)'
)
_PREFIX = re.compile(r'^(?:\s*\[[^\]]+\]\s*)+')


def candidate_from_filename(filename):
    stem = unicodedata.normalize('NFKC', os.path.splitext(os.path.basename(os.fspath(filename)))[0])
    stem = _PREFIX.sub('', stem).strip()
    marker = _MARKER.search(stem)
    identity = parse_episode_identity(filename)
    if (not marker or identity['kind'] != 'episode' or not identity['number']
            or float(marker['number']) != identity['number']):
        return None
    title = re.sub(r'[._]+', ' ', stem[:marker.start()]).strip(' -')
    if not title or not any(char.isalnum() for char in title):
        return None
    return {'title': title, 'key': ' '.join(title.casefold().split()),
            'season': identity.get('season'), 'episode': identity['number']}


def group_candidates(filenames):
    groups = defaultdict(list)
    unresolved = []
    for filename in filenames:
        candidate = candidate_from_filename(filename)
        if candidate is None:
            unresolved.append(filename)
        else:
            groups[candidate['key']].append((filename, candidate))
    return dict(groups), unresolved
