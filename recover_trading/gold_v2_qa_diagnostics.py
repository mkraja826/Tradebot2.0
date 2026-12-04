"""Bounded read-only Gold diagnostics; no exchange access or trading changes."""
import argparse
import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

TERMINAL = frozenset(('closed', 'terminal_no_fill', 'terminal_no_submission'))
VALID_DATA = frozenset(('observed', 'historical_volatility_corroborated'))


def token(value):
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}', value) else None


def age(now, stamp):
    return max(0, now - stamp) if type(stamp) is int and stamp <= now else None


def controller(value):
    value = value if isinstance(value, dict) else {}
    return {k: token(value.get(k)) for k in ('status', 'execution_status', 'management_status', 'post_entry_observation')}


def errors(value):
    value = value if isinstance(value, dict) else {}
    return {k: token(v) for k, v in value.items() if token(k) and token(v)}


def read_only(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=2)


def report(scan_db, *, runtime_json=None, episode_db=None, source='observer', now=None, limit=240):
    """Report facts separately by source; missing data is never evidence of flatness."""
    if source not in ('observer', 'execution') or type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError('invalid_diagnostic_scope')
    now = int(time.time()) if now is None else int(now)
    out = dict(version='gold-v2-qa-diagnostics.1', source=source, observed_at=now, execution_effect='none')
    try:
        with closing(read_only(scan_db)) as db:
            rows = db.execute('SELECT boundary,started,finished,detail FROM scans ORDER BY boundary DESC,started DESC LIMIT ?', (limit,)).fetchall()
        counts, blockers = Counter(), Counter()
        latest = None
        for boundary, started, finished, detail in rows:
            d = json.loads(detail)
            scan = d.get('scan')
            status = token(scan.get('data_status')) if isinstance(scan, dict) else None
            counts[status or 'scan_unavailable'] += 1
            if latest is not None:
                continue
            frames = {}
            for frame in ('300', '900', '3600'):
                q = (scan or {}).get('data_quality', {}).get(frame, {})
                w = (scan or {}).get('input_windows', {}).get(frame, {})
                state = token(q.get('status'))
                stamp = w.get('last_closed_at')
                frames[frame] = dict(status=state or 'unknown', strict_quality=token(q.get('strict_quality')), bars=w.get('bars') if type(w.get('bars')) is int else None, last_closed_at=stamp if type(stamp) is int else None, age_seconds=age(now, stamp))
                if state not in VALID_DATA:
                    blockers[f'{frame}s:{state or "unknown"}'] += 1
            latest = dict(boundary=boundary, finished=finished, age_seconds=age(now, finished), data_status=status or 'scan_unavailable', frames=frames, controller=controller(d.get('controller')), errors=errors(d.get('errors')), candidate_count=len(scan['engine_candidates']) if isinstance(scan, dict) and isinstance(scan.get('engine_candidates'), list) else None, matches_engine=scan.get('matches_engine') if isinstance(scan, dict) and type(scan.get('matches_engine')) is bool else None)
        out['scan'] = dict(status='observed' if latest else 'empty', count=len(rows), latest=latest, recent_data_status_counts=dict(counts), latest_frame_blockers=dict(blockers))
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, KeyError):
        out['scan'] = dict(status='unavailable', latest=None)
    out['runtime'] = dict(status='not_requested')
    if runtime_json is not None:
        try:
            with Path(runtime_json).open() as f:
                d = json.load(f)
            if d.get('symbol') != 'XAUTUSD':
                raise ValueError('wrong_symbol')
            out['runtime'] = dict(status='observed', age_seconds=age(now, d.get('timestamp')), execution_enabled=d.get('execution_enabled') if type(d.get('execution_enabled')) is bool else None, controller=controller(d.get('controller')), errors=errors(d.get('errors')), pause_reason=token(d.get('pause_reason')))
        except (OSError, ValueError, TypeError, AttributeError):
            out['runtime'] = dict(status='unavailable')
    out['episodes'] = dict(status='not_requested', unresolved=None)
    if episode_db is not None:
        try:
            with closing(read_only(episode_db)) as db:
                rows = db.execute('SELECT (SELECT result FROM gold_v2_episode_observations o WHERE o.client_id=e.client_id ORDER BY observed_at DESC LIMIT 1) FROM gold_v2_episodes e').fetchall()
            states = Counter(token(json.loads(r[0]).get('status')) or 'unknown' if r[0] else 'unobserved' for r in rows)
            out['episodes'] = dict(status='observed', total=sum(states.values()), unresolved=sum(v for k,v in states.items() if k not in TERMINAL), states=dict(states))
        except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError):
            out['episodes'] = dict(status='unavailable', unresolved=None)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('scan_db', type=Path)
    p.add_argument('--source', choices=('observer','execution'), default='observer')
    p.add_argument('--runtime-json', type=Path)
    p.add_argument('--episode-db', type=Path)
    p.add_argument('--limit', type=int, default=240)
    a = p.parse_args()
    print(json.dumps(report(a.scan_db, runtime_json=a.runtime_json, episode_db=a.episode_db, source=a.source, limit=a.limit), allow_nan=False, sort_keys=True))


if __name__ == '__main__':
    main()
