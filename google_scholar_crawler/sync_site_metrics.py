"""Publish validated crawler totals and a small same-origin metrics feed."""

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


AUTHOR_ID = 'XDljV4YAAAAJ'
SOURCE_URL = 'https://raw.githubusercontent.com/Xiaoxi-Li1/Xiaoxi-Li1.github.io/google-scholar-stats/gs_data.json'
MAX_SAFE_INTEGER = 9_007_199_254_740_991


def valid_count(value):
    return type(value) is int and 0 <= value <= MAX_SAFE_INTEGER


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError('Missing statistics timestamp')
    date = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return date.replace(tzinfo=timezone.utc) if date.tzinfo is None else date.astimezone(timezone.utc)


def prepare(source, previous, now=None):
    if not isinstance(source, dict) or source.get('scholar_id') != AUTHOR_ID:
        raise ValueError('Unexpected Scholar author')
    updated = timestamp(source.get('updated'))
    now = now or datetime.now(timezone.utc)
    if updated > now + timedelta(minutes=5):
        raise ValueError('Statistics timestamp is in the future')
    if previous.get('source_updated') and updated < timestamp(previous['source_updated']):
        raise ValueError('Refusing to replace newer statistics with an older source')
    for key in ['citedby', 'github_stars']:
        value = source.get(key)
        if not valid_count(value):
            raise ValueError('Missing or invalid ' + key)
        if value == 0 and previous.get(key, 0) > 0:
            raise ValueError('Refusing a zero total after an established positive ' + key)
    publications = source.get('publications')
    if not isinstance(publications, dict) or not publications:
        raise ValueError('Missing per-paper statistics')
    counts = {}
    for key, paper in sorted(publications.items()):
        if not key.startswith(AUTHOR_ID + ':') or not isinstance(paper, dict) or not valid_count(paper.get('num_citations')):
            raise ValueError('Invalid per-paper statistics: ' + key)
        counts[key] = {'num_citations': paper['num_citations']}
    as_of = updated.isoformat().replace('+00:00', 'Z')
    tenths = (source['github_stars'] + 50) // 100
    profile = {
        'source_url': SOURCE_URL,
        'source_updated': as_of,
        'citedby': source['citedby'],
        'github_stars': source['github_stars'],
        'github_stars_k': f'{tenths // 10}.{tenths % 10}k',
    }
    feed = {
        'scholar_id': AUTHOR_ID,
        'updated': as_of,
        'citedby': source['citedby'],
        'github_stars': source['github_stars'],
        'publications': counts,
    }
    return profile, feed


def sync(source_path, root):
    profile_path = root / '_data/profile_metrics.json'
    source = json.loads(source_path.read_text(encoding='utf-8'))
    previous = json.loads(profile_path.read_text(encoding='utf-8'))
    profile, feed = prepare(source, previous)
    outputs = [(profile_path, profile), (root / 'assets/data/scholar-metrics.json', feed)]
    changed = []
    for path, value in outputs:
        content = json.dumps(value, ensure_ascii=False, indent=2) + '\n'
        if path.exists() and path.read_text(encoding='utf-8') == content:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        changed.append(str(path.relative_to(root)))
    print(json.dumps({'updated': profile['source_updated'], 'citedby': profile['citedby'],
                      'github_stars': profile['github_stars'], 'changed': changed}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    sync(args.source, args.root)
