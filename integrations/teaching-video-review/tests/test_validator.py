import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'plugins/teaching-video-review/skills/review-teaching-video'
spec = importlib.util.spec_from_file_location('validator', SKILL / 'scripts/validate_review.py')
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


def fixture():
    report = json.loads((SKILL / 'assets/review.json').read_text())
    report['evidence'][0]['status'] = 'viewed'
    report['evidence'][0]['reviewer'] = 'visual-reader'
    report['coverage'][0]['status'] = 'reviewed'
    report['cards'][0]['claims'][0].update(basis='visible', outcome='observed')
    report['qa'].update(status='PASS', reviewer='independent-qa', reviewed_card_ids=['card-1'])
    report['qa']['payload_sha256'] = v.payload_hash(report)
    return report


class ValidatorTests(unittest.TestCase):
    def assert_invalid(self, report, match):
        report['qa']['payload_sha256'] = v.payload_hash(report)
        self.assertTrue(any(match in e for e in v.validate(report)), v.validate(report))

    def test_valid(self):
        self.assertEqual(v.validate(fixture()), [])

    def test_example_pending(self):
        self.assertEqual(v.validate(json.loads((SKILL / 'assets/review.json').read_text())), [])

    def test_timestamp_bounds(self):
        for start, end in [(-1, 5), (5, 5), (10, 9), (0, 61), (True, 5)]:
            with self.subTest(start=start, end=end):
                report = fixture(); report['evidence'][0].update(start=start, end=end)
                self.assert_invalid(report, 'invalid interval')
        for value in (float('nan'), float('inf')):
            report = fixture(); report['evidence'][0]['end'] = value
            self.assertTrue(any('invalid interval' in e for e in v.validate(report)))

    def test_gap_and_overlap(self):
        for boundary in (29, 31):
            report = fixture()
            report['coverage'] = [dict(source_id='source-1', start=0, end=30, status='unreviewed', evidence_ids=[]),
                                  dict(source_id='source-1', start=boundary, end=60, status='unreviewed', evidence_ids=[])]
            self.assert_invalid(report, 'gap or overlap')

    def test_scope_and_card_bounds(self):
        report = fixture(); report['scope'][0]['end'] = 5
        self.assert_invalid(report, 'outside requested scope')
        report = fixture(); report['cards'][0]['end'] = 5
        self.assert_invalid(report, 'card evidence outside interval')

    def test_prepared_is_not_viewed(self):
        report = fixture(); report['evidence'][0]['status'] = 'prepared'
        self.assert_invalid(report, 'requires viewed visual evidence')

    def test_transcript_cannot_prove_observed(self):
        report = fixture(); report['evidence'][0]['kind'] = 'transcript'
        self.assert_invalid(report, 'requires viewed visual evidence')

    def test_stale_qa(self):
        report = fixture(); report['cards'][0]['claims'][0]['text'] += ' changed'
        self.assertIn('QA payload hash stale or missing', v.validate(report))

    def test_source_metadata_immutable_and_path_portable(self):
        report = fixture(); report['sources'][0]['duration_seconds'] = 70
        self.assert_invalid(report, 'metadata hash mismatch')
        report = fixture(); report['sources'][0]['path'] = 'moved/source.mp4'
        report['qa']['payload_sha256'] = v.payload_hash(report)
        self.assertEqual(v.validate(report), [])
        report['evidence'][0]['source_metadata_sha256'] = '0' * 64
        self.assert_invalid(report, 'stale source metadata reference')

    def test_independent_qa_and_all_cards(self):
        report = fixture(); report['qa']['reviewer'] = report['review']['reviewer']
        self.assert_invalid(report, 'independent reviewer')
        report = fixture(); report['qa']['reviewed_card_ids'] = []
        self.assert_invalid(report, 'all cards reviewed')
        report = fixture(); report['qa']['full_accuracy_verified'] = True
        self.assert_invalid(report, 'must not certify full accuracy')

    def test_complete_depth_blockers(self):
        report = fixture(); report['depth'].update(achieved='complete_instructional_transfer', complete=True, blocking_gaps=['missing UI step'])
        self.assert_invalid(report, 'depth cannot be complete')

    def test_pending_and_failed_qa_can_have_no_reviewer(self):
        for status in ('PENDING', 'FAIL'):
            report = fixture(); report['qa'].update(status=status, reviewer=None)
            self.assertEqual(v.validate(report), [])
        report = fixture(); report['qa']['reviewer'] = None
        self.assert_invalid(report, 'independent reviewer')

    def test_all_depths_reject_incomplete_and_downgrade(self):
        for level in ('overview', 'sequential', 'complete_instructional_transfer'):
            for field in ('unreviewed', 'blocking_gaps'):
                report = fixture()
                report['depth'].update(requested=level, achieved=level, complete=True, unreviewed=[], blocking_gaps=[])
                report['depth'][field] = ['remaining work']
                self.assert_invalid(report, 'depth cannot be complete')
        report = fixture()
        report['depth'].update(requested='sequential', achieved='overview', complete=True, unreviewed=[], blocking_gaps=[])
        self.assert_invalid(report, 'below requested depth')
        report = fixture()
        report['depth'].update(requested='sequential', achieved='sequential', complete=True, unreviewed=[], blocking_gaps=[])
        report['qa']['payload_sha256'] = v.payload_hash(report)
        self.assertEqual(v.validate(report), [])

    def test_claimed_requires_consumed_evidence(self):
        for kind in ('transcript', 'document'):
            report = fixture()
            report['cards'][0]['claims'][0].update(basis='source_statement', outcome='claimed')
            report['evidence'][0].update(kind=kind, status='viewed')
            report['qa']['payload_sha256'] = v.payload_hash(report)
            self.assertEqual(v.validate(report), [])
            report['evidence'][0]['status'] = 'prepared'
            self.assert_invalid(report, 'claimed outcome requires viewed evidence')

    def test_unknown_refs_and_duplicates(self):
        report = fixture(); report['cards'][0]['claims'][0]['evidence_ids'] = ['missing']
        self.assert_invalid(report, 'unknown evidence')
        report = fixture(); report['sources'].append(copy.deepcopy(report['sources'][0]))
        self.assert_invalid(report, 'duplicate id')

    def test_file_hashes_and_escape(self):
        report = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            for item in report['sources'] + report['evidence']:
                path = Path(tmp) / item['path']; path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'fixture')
                item['sha256'] = hashlib.sha256(b'fixture').hexdigest()
            report['sources'][0]['metadata_sha256'] = v.source_hash(report['sources'][0])
            report['evidence'][0]['source_metadata_sha256'] = report['sources'][0]['metadata_sha256']
            report['qa']['payload_sha256'] = v.payload_hash(report)
            self.assertEqual(v.validate(report, tmp), [])
            (Path(tmp) / report['evidence'][0]['path']).write_bytes(b'tampered')
            self.assertTrue(any('file SHA256 mismatch' in e for e in v.validate(report, tmp)))
            report['evidence'][0]['path'] = '../escape.png'
            self.assert_invalid(report, 'path must remain inside')


if __name__ == '__main__':
    unittest.main()
