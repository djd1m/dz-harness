#!/usr/bin/env python3
"""Structural/provenance checks only: PASS is never a certificate of truth."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def source_hash(source):
    return canonical_hash({k: v for k, v in source.items() if k not in ('metadata_sha256', 'path')})


def payload_hash(report):
    return canonical_hash({k: v for k, v in report.items() if k != 'qa'})


def validate(report, evidence_root=None):
    errors = []
    def check(condition, message):
        if not condition:
            errors.append(message)
        return condition
    def number(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    def digest(x):
        return isinstance(x, str) and re.fullmatch(r'[0-9a-f]{64}', x) is not None
    def string(x):
        return isinstance(x, str) and bool(x.strip())
    def rows(name):
        value = report.get(name)
        if not check(isinstance(value, list), name + ' must be a list'):
            return []
        check(all(isinstance(x, dict) for x in value), name + ' entries must be objects')
        return [x for x in value if isinstance(x, dict)]
    def index(values, label):
        result = {}
        for item in values:
            key = item.get('id')
            if check(string(key), label + ' needs string id'):
                check(key not in result, label + ' duplicate id: ' + key)
                result[key] = item
        return result
    def file_check(item, label):
        check(digest(item.get('sha256')), label + ' needs SHA256')
        path = item.get('path')
        if not check(string(path), label + ' needs relative path'):
            return
        rel = Path(path)
        safe = not rel.is_absolute() and '..' not in rel.parts
        check(safe, label + ' path must remain inside evidence root')
        if evidence_root is not None and safe:
            root = Path(evidence_root).resolve()
            target = (root / rel).resolve()
            if not check(target.is_relative_to(root), label + ' path escapes root'):
                return
            if not check(target.is_file(), label + ' file missing: ' + path):
                return
            h = hashlib.sha256()
            with target.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    h.update(block)
            check(h.hexdigest() == item.get('sha256'), label + ' file SHA256 mismatch')
    if not isinstance(report, dict):
        return ['report must be an object']
    check(report.get('schema_version') == 1, 'schema_version must be 1')
    sources = index(rows('sources'), 'source')
    check(bool(sources), 'at least one source required')
    for sid, source in sources.items():
        file_check(source, 'source ' + sid)
        check(number(source.get('duration_seconds')) and source['duration_seconds'] > 0,
              'source duration must be finite and positive')
        try:
            check(source.get('metadata_sha256') == source_hash(source), 'source metadata hash mismatch: ' + sid)
        except (ValueError, TypeError):
            errors.append('source metadata not canonical JSON: ' + sid)
    def interval(row, label, scopes=None):
        sid, start, end = row.get('source_id'), row.get('start'), row.get('end')
        if not check(isinstance(sid, str) and sid in sources, label + ' unknown source'):
            return False
        duration = sources[sid].get('duration_seconds')
        valid = number(start) and number(end) and number(duration) and 0 <= start < end <= duration
        if not check(valid, label + ' invalid interval (finite, 0 <= start < end <= duration required)'):
            return False
        if scopes is not None:
            return check(any(s['source_id'] == sid and s['start'] <= start and end <= s['end'] for s in scopes),
                         label + ' interval outside requested scope')
        return True
    scopes = [x for x in rows('scope') if interval(x, 'scope')]
    check(bool(scopes), 'nonempty valid scope required')
    for sid in sources:
        ordered = sorted((s for s in scopes if s['source_id'] == sid), key=lambda s: s['start'])
        for left, right in zip(ordered, ordered[1:]):
            check(left['end'] <= right['start'], 'requested scopes overlap')
    evidence = index(rows('evidence'), 'evidence')
    for eid, ev in evidence.items():
        interval(ev, 'evidence ' + eid, scopes)
        file_check(ev, 'evidence ' + eid)
        check(ev.get('kind') in ('frame', 'video', 'audio', 'transcript', 'document'), 'invalid evidence kind')
        check(ev.get('status') in ('prepared', 'viewed', 'unavailable'), 'invalid evidence status')
        if ev.get('status') == 'viewed':
            check(string(ev.get('reviewer')), 'viewed evidence needs reviewer')
        sid = ev.get('source_id')
        if isinstance(sid, str) and sid in sources:
            check(ev.get('source_metadata_sha256') == sources[sid].get('metadata_sha256'),
                  'stale source metadata reference: ' + eid)
    def refs(row, label):
        ids = row.get('evidence_ids')
        if not check(isinstance(ids, list) and all(isinstance(x, str) for x in ids), label + ' needs evidence_ids list'):
            return []
        check(len(ids) == len(set(ids)), label + ' duplicate evidence reference')
        for eid in ids:
            check(eid in evidence, label + ' unknown evidence: ' + eid)
        return [evidence[x] for x in ids if x in evidence]
    coverage = rows('coverage')
    valid_coverage = []
    for item in coverage:
        if interval(item, 'coverage', scopes):
            valid_coverage.append(item)
        check(item.get('status') in ('reviewed', 'non_demo', 'unreviewed', 'unavailable'), 'invalid coverage status')
        linked = refs(item, 'coverage')
        if item.get('status') in ('reviewed', 'non_demo'):
            check(any(x.get('status') == 'viewed' for x in linked), 'reviewed coverage requires viewed evidence')
        for ev in linked:
            check(ev.get('source_id') == item.get('source_id'), 'coverage evidence source mismatch')
            if all(number(x.get(k)) for x in (ev, item) for k in ('start', 'end')):
                check(item['start'] <= ev['start'] < ev['end'] <= item['end'], 'coverage evidence outside interval')
    for scope in scopes:
        items = sorted((c for c in valid_coverage if c['source_id'] == scope['source_id'] and
                        scope['start'] <= c['start'] and c['end'] <= scope['end']), key=lambda c: c['start'])
        cursor = scope['start']
        for item in items:
            check(item['start'] == cursor, 'coverage gap or overlap')
            cursor = item['end']
        check(cursor == scope['end'], 'coverage does not reach scope end')
    cards = index(rows('cards'), 'card')
    for cid, card in cards.items():
        interval(card, 'card ' + cid, scopes)
        claims = card.get('claims')
        if not check(isinstance(claims, list) and bool(claims), 'card needs nonempty claims: ' + cid):
            continue
        for claim in claims:
            if not check(isinstance(claim, dict), 'claim must be object'):
                continue
            check(string(claim.get('text')), 'claim needs text')
            check(claim.get('basis') in ('visible', 'source_statement', 'inference'), 'invalid claim basis')
            check(claim.get('outcome') in ('observed', 'claimed', 'not_shown', 'unclear'), 'invalid claim outcome')
            linked = refs(claim, 'claim')
            for ev in linked:
                check(ev.get('source_id') == card.get('source_id'), 'card evidence source mismatch')
                if all(number(x.get(k)) for x in (ev, card) for k in ('start', 'end')):
                    check(card['start'] <= ev['start'] < ev['end'] <= card['end'], 'card evidence outside interval')
            if claim.get('outcome') == 'observed':
                check(claim.get('basis') == 'visible', 'observed claim must have visible basis')
                check(any(e.get('status') == 'viewed' and e.get('kind') in ('frame', 'video') for e in linked),
                      'observed claim requires viewed visual evidence')
            if claim.get('outcome') == 'claimed':
                check(any(e.get('status') == 'viewed' for e in linked), 'claimed outcome requires viewed evidence')
    depth = report.get('depth', {})
    if not isinstance(depth, dict):
        depth = {}; errors.append('depth must be object')
    levels = ('overview', 'sequential', 'complete_instructional_transfer')
    for field in ('requested', 'achieved'):
        check(depth.get(field) in levels, 'invalid depth ' + field)
    check(isinstance(depth.get('complete'), bool), 'depth.complete must be boolean')
    for field in ('unreviewed', 'blocking_gaps'):
        check(isinstance(depth.get(field), list), 'depth.' + field + ' must be list')
    if depth.get('complete'):
        check(not depth.get('unreviewed') and not depth.get('blocking_gaps') and
              all(c.get('status') in ('reviewed', 'non_demo') for c in coverage), 'depth cannot be complete with unreviewed content or blocking gaps')
        if depth.get('requested') in levels and depth.get('achieved') in levels:
            check(levels.index(depth['achieved']) >= levels.index(depth['requested']),
                  'complete depth cannot be below requested depth')
    review = report.get('review', {})
    qa = report.get('qa', {})
    if not isinstance(review, dict):
        review = {}; errors.append('review must be object')
    if not isinstance(qa, dict):
        qa = {}; errors.append('qa must be object')
    check(string(review.get('reviewer')), 'review needs reviewer identity')
    check(qa.get('reviewer') is None or string(qa.get('reviewer')), 'QA reviewer must be null or a nonempty identity')
    if qa.get('status') == 'PASS':
        check(string(qa.get('reviewer')) and qa.get('reviewer') != review.get('reviewer'), 'QA PASS requires independent reviewer identity')
    check(qa.get('status') in ('PASS', 'FAIL', 'PENDING'), 'invalid QA status')
    check(qa.get('full_accuracy_verified') is False, 'QA must not certify full accuracy')
    reviewed = qa.get('reviewed_card_ids')
    if check(isinstance(reviewed, list) and all(isinstance(x, str) for x in reviewed), 'QA needs reviewed_card_ids'):
        check(len(reviewed) == len(set(reviewed)), 'duplicate QA card id')
        check(set(reviewed) <= set(cards), 'unknown QA card id')
        if qa.get('status') == 'PASS':
            check(set(reviewed) == set(cards), 'QA PASS requires all cards reviewed')
    try:
        check(qa.get('payload_sha256') == payload_hash(report), 'QA payload hash stale or missing')
    except (ValueError, TypeError):
        errors.append('payload not canonical JSON')
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--evidence-root', type=Path, help='Also verify source/evidence bytes under this root')
    parser.add_argument('--payload-hash', action='store_true', help='Print semantic payload hash for QA binding')
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_text(encoding='utf-8'))
        if args.payload_hash:
            print(payload_hash(report)); return 0
        errors = validate(report, args.evidence_root)
    except (ValueError, TypeError, OSError) as exc:
        errors = [str(exc)]
    print(json.dumps({'schema_status': 'FAIL' if errors else 'PASS', 'truth_verified': False,
                      'files_verified': args.evidence_root is not None and not errors, 'errors': errors}, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
