import unittest

from scripts import work_catalog_rollout_check


def migration_payload(worker_id='worker-a:1', revision=7, **overrides):
    migration = {
        'status': 'ok',
        'automated_parity_ok': True,
        'mismatch_count': 0,
        'approved_projection_ok': True,
        'approved_mismatch_count': 0,
        'pending_review_count': 0,
        'worker_id': worker_id,
        'snapshot_revision': revision,
        'database_revision': revision,
        'cached_revision': revision,
        'cache_revision_matches_database': True,
        'runtime_observation': {
            'catalog_reads_since_start': 10,
            'legacy_fallback_reads_since_start': 0,
            'catalog_load_failures_since_start': 0,
        },
        'retirement': {'automated_eligible': True, 'blockers': [], 'completed': True},
    }
    migration.update(overrides)
    return {'status': 'ok', 'migration': migration}


class WorkCatalogRolloutCheckTests(unittest.TestCase):
    def test_build_report_accepts_complete_consistent_worker_set(self):
        report = work_catalog_rollout_check.build_report(
            [migration_payload(), migration_payload('worker-b:2'), migration_payload()],
            expected_worker_count=2,
            observation_seconds=60,
            minimum_observation_seconds=55,
            observed_at='2026-07-28T00:00:00+00:00',
        )

        self.assertTrue(report['automated_gate_ok'])
        self.assertFalse(report['manual_signoff_required'])
        self.assertEqual(report['observed_worker_count'], 2)
        self.assertFalse(report['retirement_readiness']['raw_inline_parity_required'])
        self.assertEqual(report['workers']['worker-a:1']['sample_count'], 2)
        self.assertEqual(report['workers']['worker-b:2']['database_revisions'], [7])

    def test_runtime_gate_accepts_approved_delta_but_retirement_stays_blocked(self):
        payload = migration_payload(
            automated_parity_ok=False,
            mismatch_count=6,
            retirement={'automated_eligible': False, 'blockers': ['catalog_inline_mismatch'], 'completed': False},
        )

        report = work_catalog_rollout_check.build_report(
            [payload],
            expected_worker_count=1,
            observation_seconds=60,
            minimum_observation_seconds=55,
        )

        self.assertTrue(report['automated_gate_ok'])
        self.assertEqual(report['workers']['worker-a:1']['errors'], [])
        self.assertFalse(report['retirement_readiness']['automated_eligible'])
        self.assertEqual(report['retirement_readiness']['blockers'], ['catalog_inline_mismatch'])

    def test_runtime_gate_rejects_unapproved_projection_drift(self):
        payload = migration_payload(approved_projection_ok=False, approved_mismatch_count=1)

        report = work_catalog_rollout_check.build_report(
            [payload],
            expected_worker_count=1,
            observation_seconds=60,
            minimum_observation_seconds=55,
        )

        self.assertFalse(report['automated_gate_ok'])
        self.assertIn(
            'catalog_approved_projection_mismatch',
            report['workers']['worker-a:1']['errors'],
        )

    def test_runtime_gate_accepts_legacy_health_contract_when_raw_parity_is_green(self):
        migration = migration_payload()['migration']
        migration.pop('approved_projection_ok')
        migration.pop('approved_mismatch_count')

        self.assertEqual(work_catalog_rollout_check._migration_errors(migration), [])

    def test_build_report_rejects_pending_fallback_revision_and_missing_worker(self):
        bad = migration_payload(
            pending_review_count=3,
            snapshot_revision=6,
            cache_revision_matches_database=False,
            runtime_observation={
                'catalog_reads_since_start': 0,
                'legacy_fallback_reads_since_start': 2,
                'catalog_load_failures_since_start': 1,
            },
            retirement={
                'automated_eligible': False,
                'blockers': ['pending_identity_reviews', 'legacy_fallback_observed'],
            },
        )
        report = work_catalog_rollout_check.build_report(
            [bad],
            expected_worker_count=2,
            observation_seconds=10,
            minimum_observation_seconds=55,
        )

        self.assertFalse(report['automated_gate_ok'])
        self.assertIn('expected_worker_set_not_observed', report['errors'])
        self.assertIn('observation_window_too_short', report['errors'])
        self.assertIn('worker_gate_failed', report['errors'])
        worker_errors = report['workers']['worker-a:1']['errors']
        self.assertIn('pending_identity_reviews', worker_errors)
        self.assertIn('legacy_fallback_observed', worker_errors)
        self.assertIn('catalog_load_failure_observed', worker_errors)
        self.assertIn('worker_catalog_revision_mismatch', worker_errors)

    def test_build_report_rejects_cross_worker_database_revision_drift(self):
        report = work_catalog_rollout_check.build_report(
            [migration_payload(revision=7), migration_payload('worker-b:2', revision=8)],
            expected_worker_count=2,
            observation_seconds=60,
            minimum_observation_seconds=55,
        )

        self.assertFalse(report['automated_gate_ok'])
        self.assertIn('workers_observed_different_database_revisions', report['errors'])

    def test_collect_report_uses_bounded_environment_and_observation_clock(self):
        times = iter([100.0, 106.0])
        calls = []
        sleeps = []
        report = work_catalog_rollout_check.collect_report(
            environ={
                'WORK_CATALOG_EXPECTED_WORKERS': 'bad',
                'WORK_CATALOG_OBSERVATION_SAMPLES': '2',
                'WORK_CATALOG_OBSERVATION_INTERVAL_SECONDS': '3',
                'WORK_CATALOG_MIN_OBSERVATION_SECONDS': '5',
            },
            json_getter=lambda path: calls.append(path) or migration_payload(),
            sleep_fn=sleeps.append,
            monotonic_fn=lambda: next(times),
        )

        self.assertTrue(report['automated_gate_ok'])
        self.assertEqual(report['expected_worker_count'], 1)
        self.assertEqual(report['observation_seconds'], 6.0)
        self.assertEqual(calls, ['/api/admin/works_health', '/api/admin/works_health'])
        self.assertEqual(sleeps, [3])

    def test_first_fetch_retry_does_not_extend_observation_window(self):
        for samples, expected_seconds, expected_ok in ((1, 0, False), (2, 5, False), (12, 55, True)):
            with self.subTest(samples=samples):
                now = 0.0
                attempts = 0

                def sleep(seconds):
                    nonlocal now
                    now += seconds

                def get(path):
                    nonlocal now, attempts
                    self.assertEqual('/api/admin/works_health', path)
                    attempts += 1
                    if attempts <= 2:
                        now += 28
                    if attempts == 1:
                        raise TimeoutError("synthetic cold start")
                    return migration_payload()

                report = work_catalog_rollout_check.collect_report(
                    environ={'WORK_CATALOG_OBSERVATION_SAMPLES': str(samples)},
                    json_getter=get,
                    sleep_fn=sleep,
                    monotonic_fn=lambda: now,
                )
                self.assertEqual(samples + 1, attempts)
                self.assertEqual(samples, report['sample_count'])
                self.assertEqual(expected_seconds, report['observation_seconds'])
                self.assertEqual(expected_ok, report['automated_gate_ok'])
                self.assertEqual(not expected_ok, 'observation_window_too_short' in report['errors'])


if __name__ == '__main__':
    unittest.main()
