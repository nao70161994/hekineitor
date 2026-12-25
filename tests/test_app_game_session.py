# ruff: noqa: F403, F405

from tests._app_test_support import *


class TestGameSessionFlow(APITestCase):
    def test_gameplay_event_endpoint_accepts_only_allowlisted_anonymous_events(self):
        with patch(
            'services.gameplay_events.safe_record_event', return_value={'event_name': 'history_reopened'}
        ) as record:
            response = self.client.post(
                '/api/gameplay_event',
                json={'event_name': 'history_reopened', 'source': 'history', 'outcome': 'success', 'result_id': 3},
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()['recorded'])
        record.assert_called_once()
        rejected = self.client.post('/api/gameplay_event', json={'event_name': 'arbitrary', 'source': 'history'})
        self.assertEqual(rejected.status_code, 400)

    def test_gameplay_event_endpoint_records_only_bounded_web_vitals(self):
        with patch('services.gameplay_events.safe_record_event') as record:
            record.side_effect = lambda event_name, **fields: gameplay_events_service.build_event(event_name, **fields)
            response = self.client.post(
                '/api/gameplay_event',
                json={
                    'event_name': 'web_vitals',
                    'source': 'system',
                    'outcome': 'success',
                    'lcp_ms': 2300,
                    'inp_ms': 180,
                    'cls_milli': 75,
                    'url': 'https://should-not-be-recorded.test/private',
                },
            )

        self.assertEqual(response.status_code, 200)
        fields = record.call_args.kwargs
        self.assertEqual((fields['lcp_ms'], fields['inp_ms'], fields['cls_milli']), (2300, 180, 75))
        self.assertNotIn('url', fields)

    def test_expired_draft_finalizes_the_anonymous_summary_as_expired(self):
        def recorded(event_name, **fields):
            return {'event_name': event_name, **fields}

        with patch('services.gameplay_events.safe_record_event', side_effect=recorded) as record:
            response = self.client.post(
                '/api/gameplay_event',
                json={'event_name': 'draft_discarded', 'source': 'draft', 'outcome': 'expired'},
            )

        self.assertEqual(response.status_code, 200)
        summary_call = next(call for call in record.call_args_list if call.args[0] == 'diagnosis_summary')
        self.assertEqual(summary_call.kwargs['summary_status'], 'expired')

    def test_start_returns_question(self):
        data = self._start()
        self.assertIn('question_id', data)
        self.assertIn('question', data)
        self.assertIn(
            data['answer_frame'],
            {
                '作品・設定の好みとして',
                '人物・関係性の好みとして',
                '普段の感覚・行動として',
            },
        )
        self.assertNotIn('q_hint', data)
        self.assertEqual(data['count'], 0)

    def test_unavailable_first_question_preserves_current_session(self):
        from app import engine as app_engine

        self._start()
        with self.client.session_transaction() as session:
            original = dict(session)

        with patch.object(app_engine, 'best_question', return_value=None):
            for path, payload in (('/api/start', {}), ('/api/resume', {'pairs': []})):
                with self.subTest(path=path):
                    response = self.client.post(path, json=payload)
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.get_json()['message'], '現在利用できる質問がありません')
                    with self.client.session_transaction() as session:
                        self.assertEqual(dict(session), original)

    def test_answer_yes(self):
        start = self._start()
        res = self.client.post('/api/answer', json={'question_id': start['question_id'], 'answer': 1.0})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn(data.get('action'), ('question', 'guess'))

    def test_retired_question_can_finish_preexisting_session_and_resume_history(self):
        from app import engine as app_engine

        retired_id = 74
        self.assertTrue(app_engine.questions[retired_id]['retired'])
        # Simulate the state returned by the previous release before retirement.
        with patch.object(app_engine, 'best_question', return_value=retired_id):
            start = self._start()
        self.assertEqual(start['question_id'], retired_id)
        response = self.client.post('/api/answer', json={'question_id': retired_id, 'answer': 1.0})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['action'], 'question')
        self.assertNotEqual(response.get_json()['question_id'], retired_id)
        with self.client.session_transaction() as session:
            self.assertEqual(session['answers'][str(retired_id)], 1.0)
        restored = self.client.post('/api/back')
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.get_json()['question_id'], retired_id)
        self.assertEqual(restored.get_json()['question'], app_engine.questions[retired_id]['text'])

        resumed = self.client.post('/api/resume', json={'pairs': [{'q_id': retired_id, 'answer': 1.0}]})
        self.assertEqual(resumed.status_code, 200)
        self.assertNotEqual(resumed.get_json()['question_id'], retired_id)
        with self.client.session_transaction() as session:
            self.assertEqual(session['answers'][str(retired_id)], 1.0)

    def test_answer_request_id_replays_the_same_question_response_without_advancing_twice(self):
        from app import engine as app_engine

        original_threshold = app_engine.config.get('guess_threshold')
        try:
            app_engine.config['guess_threshold'] = 1.0
            start = self._start()
            payload = {
                'question_id': start['question_id'],
                'answer': 1.0,
                'answer_request_id': 'answer_question_replay_001',
            }
            first = self.client.post('/api/answer', json=payload)
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.get_json()['action'], 'question')
            with self.client.session_transaction() as sess:
                asked_after_first = list(sess['asked'])
                answers_after_first = dict(sess['answers'])

            replay = self.client.post('/api/answer', json=payload)

            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.get_json(), first.get_json())
            with self.client.session_transaction() as sess:
                self.assertEqual(sess['asked'], asked_after_first)
                self.assertEqual(sess['answers'], answers_after_first)
                self.assertEqual(sess['last_answer_request']['request_id'], payload['answer_request_id'])
        finally:
            app_engine.config['guess_threshold'] = original_threshold

    def test_answer_request_id_replays_guess_and_rejects_payload_changes(self):
        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(question_id): 1.0 for question_id in range(29)}
            sess['asked'] = list(range(30))
            sess['idk_streak'] = 0
        payload = {
            'question_id': 29,
            'answer': 1.0,
            'answer_request_id': 'answer_guess_replay_001',
        }
        first = self.client.post('/api/answer', json=payload)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json()['action'], 'guess')

        replay = self.client.post('/api/answer', json=payload)
        changed = self.client.post('/api/answer', json={**payload, 'answer': -1.0})
        new_request = self.client.post(
            '/api/answer',
            json={**payload, 'answer_request_id': 'answer_guess_replay_002'},
        )

        self.assertEqual(replay.get_json(), first.get_json())
        self.assertEqual(changed.status_code, 409)
        self.assertIn('異なる回答', changed.get_json()['message'])
        self.assertEqual(new_request.status_code, 409)
        self.assertIn('現在の質問ID', new_request.get_json()['message'])

    def test_answer_request_id_is_bounded_and_validated(self):
        start = self._start()
        invalid = self.client.post(
            '/api/answer',
            json={'question_id': start['question_id'], 'answer': 1.0, 'answer_request_id': 'bad id'},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn('answer_request_id', invalid.get_json()['message'])

    def test_back_no_history(self):
        self._start()
        res = self.client.post('/api/back')
        data = res.get_json()
        self.assertEqual(data['status'], 'no_history')

    def test_back_after_answer(self):
        start = self._start()
        self.client.post('/api/answer', json={'question_id': start['question_id'], 'answer': 1.0})
        res = self.client.post('/api/back')
        data = res.get_json()
        self.assertIn('question_id', data)
        self.assertIn('question', data)
        with self.client.session_transaction() as session:
            summary = session[gameplay_events_service.SUMMARY_SESSION_KEY]
            self.assertEqual(summary['back_count'], 1)

    def test_back_no_duplicate_question(self):
        start = self._start()
        q0 = start['question_id']
        res1 = self.client.post('/api/answer', json={'question_id': q0, 'answer': 1.0})
        self.client.post('/api/back')
        res2 = self.client.post('/api/answer', json={'question_id': q0, 'answer': 1.0})
        data2 = res2.get_json()
        if data2.get('action') == 'question':
            self.assertNotEqual(data2['question_id'], q0)

    def test_back_does_not_count_one_answer_twice_for_stable_leader(self):
        from app import engine as app_engine

        raw_probabilities = [0.0] * len(app_engine.fetishes)
        raw_probabilities[0] = 0.06
        raw_probabilities[1] = 0.03
        for index in range(2, 92):
            raw_probabilities[index] = 0.91 / 90
        top_id = app_engine.fetishes[0]['id']
        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(i): 1.0 for i in range(19)}
            sess['asked'] = list(range(20))
            sess['idk_streak'] = 0
            sess['confidence_history'] = [{'top_id': top_id}] * 2
            sess['continued'] = True  # Twenty-plus questions now require an extension.
        with (
            patch.object(app_engine, 'posteriors', return_value=raw_probabilities),
            patch.object(app_engine, 'best_disambiguating_question', return_value=20),
        ):
            first = self.client.post('/api/answer', json={'question_id': 19, 'answer': 1.0})
            self.assertEqual(first.get_json()['action'], 'question')
            self.assertEqual(self.client.post('/api/back').get_json()['question_id'], 19)
            revised = self.client.post('/api/answer', json={'question_id': 19, 'answer': 0.5})
            self.assertEqual(revised.get_json()['action'], 'question')
            with self.client.session_transaction() as sess:
                self.assertEqual(sess['last_stopping_assessment']['stable_answers'], 3)

    def test_back_recalculates_remaining_unknown_streak_and_invalidates_replay(self):
        from app import engine as app_engine

        with self.client.session_transaction() as sess:
            sess['asked'] = [0, 1, 2, 3]
            sess['answers'] = {'0': 1.0, '1': 0.0, '2': 0.0}
            sess['idk_streak'] = 2
        with patch.object(app_engine, 'best_question', return_value=4):
            answered = self.client.post(
                '/api/answer',
                json={'question_id': 3, 'answer': 0, 'answer_request_id': 'answer_undo_streak_001'},
            )
            self.assertEqual(answered.get_json()['action'], 'question')
            with self.client.session_transaction() as sess:
                self.assertEqual(sess['idk_streak'], 3)
            restored = self.client.post('/api/back')
            self.assertEqual(restored.get_json()['question_id'], 3)
            with self.client.session_transaction() as sess:
                self.assertEqual(sess['idk_streak'], 2)
                self.assertNotIn('last_answer_request', sess)
            revised = self.client.post(
                '/api/answer',
                json={'question_id': 3, 'answer': 0, 'answer_request_id': 'answer_undo_streak_002'},
            )
            self.assertEqual(revised.get_json()['action'], 'question')
            with self.client.session_transaction() as sess:
                self.assertEqual(sess['idk_streak'], 3)

    def test_back_restores_exact_shown_question_context(self):
        from app import engine as app_engine

        start = self._start()
        q0 = start['question_id']
        expected = dict(start)
        expected.update(
            {
                'question': '表示時だけの質問variant',
                'axis': '表示時の軸',
                'hint': '表示時の進行ヒント',
                'progress_message': '表示時の進捗文言',
                'contradictions': [{'question_id': 999, 'message': '表示時の矛盾'}],
            }
        )
        with self.client.session_transaction() as sess:
            shown = dict(sess['shown_question_payloads'])
            shown[str(q0)] = expected
            sess['shown_question_payloads'] = shown
        self.client.post('/api/answer', json={'question_id': q0, 'answer': 1.0})

        restored = self.client.post('/api/back').get_json()

        self.assertEqual(restored, expected)
        self.assertNotEqual(restored['question'], app_engine.questions[q0]['text'])

    def test_test_play_is_excluded_from_runtime_analytics(self):
        from app import engine as app_engine

        with self.client.session_transaction() as sess:
            test_play_service.enable(sess)
        with (
            patch.object(app_engine, 'increment_start_count') as increment_start,
            patch.object(app_engine, 'increment_play_count') as increment_play,
            patch.object(app_engine, 'log_guessed') as log_guessed,
            patch.object(app_engine, 'log_dropoff') as log_dropoff,
            patch('services.question_events.safe_record_event') as record_question,
            patch('services.result_exposure.safe_record_result') as record_exposure,
            patch('services.share_events.safe_record_event') as record_share,
        ):
            start = self.client.post('/api/start').get_json()
            qid = start['question_id']
            result = None
            for _ in range(35):
                result = self.client.post('/api/answer', json={'question_id': qid, 'answer': 1.0}).get_json()
                if result.get('action') == 'guess':
                    break
                qid = result['question_id']

            self.assertEqual(result.get('action'), 'guess')
            increment_start.assert_not_called()
            increment_play.assert_not_called()
            log_guessed.assert_not_called()
            record_question.assert_not_called()
            record_exposure.assert_not_called()

            with self.client.session_transaction() as sess:
                sess['completed'] = False
                sess['dropoff_recorded'] = False
            self.client.post('/api/dropoff')
            log_dropoff.assert_not_called()
            record_question.assert_not_called()

            share = self.client.post('/api/share_event', json={'event_name': 'share_click'})
            self.assertTrue(share.get_json()['learning_disabled'])
            record_share.assert_not_called()

    def test_test_play_admin_link_enables_banner_and_survives_start(self):
        headers = self._admin_headers()
        plain = self.client.get('/?sandbox=1')
        self.assertEqual(plain.status_code, 200)
        self.assertNotIn('テストプレイ中', plain.data.decode('utf-8'))

        res = self.client.post('/admin/test_play/start', headers=headers, follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.headers.get('Location'), '/')
        banner = self.client.get('/')
        self.assertIn('テストプレイ中：この診断は学習に反映されません', banner.data.decode('utf-8'))
        self.client.post('/api/start')
        with self.client.session_transaction() as sess:
            self.assertTrue(test_play_service.is_learning_disabled(sess))

    def test_test_play_stop_disables_flag_and_admin_status_updates(self):
        headers = self._admin_headers()
        normal_admin = self.client.get('/admin', headers=headers)
        self.assertIn('通常モード', normal_admin.data.decode('utf-8'))
        self.assertIn('data-action="test-play-start"', normal_admin.data.decode('utf-8'))

        self.client.post('/admin/test_play/start', headers=headers)
        active_admin = self.client.get('/admin', headers=headers)
        active_body = active_admin.data.decode('utf-8')
        self.assertIn('学習OFFテストプレイ中', active_body)
        self.assertIn('data-action="test-play-stop"', active_body)
        self.assertIn('テストプレイ開始/終了履歴', active_body)
        self.assertIn('test_play_start', active_body)
        self.assertIn('学習OFFテストプレイ中へ変更', active_body)

        res = self.client.post('/admin/test_play/stop', headers=headers, follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.headers.get('Location'), '/admin')
        with self.client.session_transaction() as sess:
            self.assertFalse(test_play_service.is_learning_disabled(sess))
        stopped_admin = self.client.get('/admin', headers=headers)
        stopped_body = stopped_admin.data.decode('utf-8')
        self.assertIn('通常モード', stopped_body)
        self.assertIn('test_play_stop', stopped_body)
        self.assertIn('通常モードへ変更', stopped_body)

        audit = self.client.get('/api/admin/audit_log', headers=headers).get_json()['audit_log']
        test_rows = [row for row in audit if row.get('action') in ('test_play_start', 'test_play_stop')]
        self.assertGreaterEqual(len(test_rows), 2)
        for row in test_rows[:2]:
            self.assertIn(row['detail']['event_name'], ('test_play_start', 'test_play_stop'))
            self.assertIn(row['detail']['mode'], ('learning_off', 'normal'))
            self.assertNotIn('remote_addr', row)
            self.assertNotIn('path', row)
            self.assertNotIn('user_agent', row)

    def test_test_play_confirm_skips_learning_and_quality_feedback(self):
        from app import engine as app_engine

        q = 8
        idx = app_engine.index_of(0)
        before_yes = app_engine.matrix['yes'][idx][q]
        before_total = app_engine.matrix['total'][idx][q]
        before_log = dict(app_engine.get_fetish_log().get(0, {}))
        with self.client.session_transaction() as sess:
            test_play_service.enable(sess)
            sess['answers'] = {str(q): 1.0}
            sess['last_guess_quality'] = {'low_confidence_extended': True, 'additional_questions': 1}

        res = self.client.post('/api/confirm', json={'correct': True, 'fetish_id': 0})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['status'], 'learned')
        self.assertTrue(res.get_json()['learning_disabled'])
        self.assertEqual(app_engine.matrix['yes'][idx][q], before_yes)
        self.assertEqual(app_engine.matrix['total'][idx][q], before_total)
        self.assertEqual(app_engine.get_fetish_log().get(0, {}), before_log)
        with self.client.session_transaction() as sess:
            self.assertIn('last_guess_quality', sess)

    def test_test_play_wrong_confirm_returns_candidates_without_saving(self):
        from app import engine as app_engine

        q = 8
        idx = app_engine.index_of(0)
        before_yes = app_engine.matrix['yes'][idx][q]
        before_total = app_engine.matrix['total'][idx][q]
        before_log = dict(app_engine.get_fetish_log().get(0, {}))
        with self.client.session_transaction() as sess:
            test_play_service.enable(sess)
            sess['answers'] = {str(q): 1.0}

        res = self.client.post(
            '/api/confirm',
            json={
                'correct': False,
                'fetish_id': 0,
                'maybe_ids': [0],
                'wrong_ids': [],
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data['status'], 'wrong')
        self.assertTrue(data['learning_disabled'])
        self.assertTrue(data['fetishes'])
        self.assertEqual(app_engine.matrix['yes'][idx][q], before_yes)
        self.assertEqual(app_engine.matrix['total'][idx][q], before_total)
        self.assertEqual(app_engine.get_fetish_log().get(0, {}), before_log)

    def test_test_play_finalize_added_skips_matrix_updates(self):
        from app import engine as app_engine

        q = self._start()['question_id']
        self.client.post('/api/answer', json={'question_id': q, 'answer': 1.0})
        f0_id = app_engine.fetishes[0]['id']
        before0 = sum(app_engine.matrix['total'][0])
        with self.client.session_transaction() as sess:
            test_play_service.enable(sess)
            sess['wrong_db_ids'] = [f0_id]
            sess['candidate_db_ids'] = [f0_id]
            sess['near_miss_db_ids'] = []
            sess['candidate_negative_factor'] = 0.3
            sess['last_guess_fetish_id'] = f0_id
            sess['last_guess_compound_ids'] = []
        res = self.client.post('/api/finalize_added', json={'items': [{'id': f0_id, 'is_new': False}]})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['status'], 'done')
        self.assertTrue(res.get_json()['learning_disabled'])
        self.assertEqual(sum(app_engine.matrix['total'][0]), before0)
        with self.client.session_transaction() as sess:
            self.assertNotIn('wrong_db_ids', sess)

    def test_test_play_add_fetish_does_not_create_new_fetish(self):
        from app import engine as app_engine

        before_len = len(app_engine.fetishes)
        with self.client.session_transaction() as sess:
            test_play_service.enable(sess)
        res = self.client.post(
            '/api/add_fetish',
            json={
                'name': 'テストプレイ限定性癖',
                'desc': '保存されない',
                'confirmed': True,
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data['status'], 'learned')
        self.assertTrue(data['learning_disabled'])
        self.assertEqual(len(app_engine.fetishes), before_len)
        self.assertIsNone(app_engine.index_of('test-play'))

    def test_test_play_keeps_inference_and_result_flow_working(self):
        headers = self._admin_headers()
        self.client.post('/admin/test_play/start', headers=headers)
        data = self._force_guess()
        self.assertEqual(data.get('action'), 'guess')
        self.assertIn('fetish_name', data)
        with self.client.session_transaction() as sess:
            self.assertNotIn('last_guess_quality', sess)

    def test_start_with_exclude_ids(self):
        res = self.client.post('/api/start', json={'exclude_ids': [0, 1]})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn('question_id', data)

    def test_start_bounds_and_normalizes_exclude_ids_before_replacing_session(self):
        with self.client.session_transaction() as session:
            session['started'] = True
            session['answers'] = {'3': 0.5}
            session['sentinel'] = 'keep'

        response = self.client.post('/api/start', json={'exclude_ids': [0] * 257})

        self.assertEqual(response.status_code, 400)
        with self.client.session_transaction() as session:
            self.assertTrue(session['started'])
            self.assertEqual(session['answers'], {'3': 0.5})
            self.assertEqual(session['sentinel'], 'keep')

        response = self.client.post('/api/start', json={'exclude_ids': [0, 0, -1, 'invalid', 999999]})
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as session:
            self.assertEqual(session['exclude_ids'], [0])

    def test_start_rejects_non_list_exclude_ids_without_clearing_session(self):
        with self.client.session_transaction() as session:
            session['started'] = True
            session['answers'] = {'2': -1.0}

        response = self.client.post('/api/start', json={'exclude_ids': {'id': 1}})

        self.assertEqual(response.status_code, 400)
        with self.client.session_transaction() as session:
            self.assertTrue(session['started'])
            self.assertEqual(session['answers'], {'2': -1.0})

    def test_guess_excludes_ids(self):
        """exclude_ids に指定された性癖が1位になっていないことを診断で確認。"""
        from app import engine as app_engine

        excl = [app_engine.fetishes[0]['id']]
        # exclude_ids を指定してスタート（_start() は使わず直接呼ぶ）
        res = self.client.post('/api/start', json={'exclude_ids': excl})
        q = res.get_json()['question_id']
        data = None
        for _ in range(20):
            res = self.client.post('/api/answer', json={'question_id': q, 'answer': 1.0})
            data = res.get_json()
            if data.get('action') == 'guess':
                break
            q = data.get('question_id', q)
        if data and data.get('action') == 'guess':
            self.assertNotIn(data.get('fetish_id'), excl)

    def test_guess_returns_top_chart(self):
        data = self._force_guess()
        if data.get('action') == 'guess':
            self.assertIn('top_chart', data)
            self.assertIsInstance(data['top_chart'], list)
            self.assertGreaterEqual(len(data['top_chart']), 1)
            self.assertIn('fetish_name', data['top_chart'][0])
            self.assertIn('probability', data['top_chart'][0])

    def test_answer_loop_terminates(self):
        """hard上限以内に必ず guess が返ること。"""
        data = self._force_guess()
        self.assertEqual(data.get('action'), 'guess')

    def test_low_confidence_at_soft_limit_guesses_before_optional_extension(self):
        import app as app_module

        raw_probabilities = [0.001] * len(app_module.engine.fetishes)
        raw_probabilities[0] = 0.50
        raw_probabilities[1] = 0.45

        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(i): 1.0 for i in range(19)}
            sess['asked'] = list(range(20))
            sess['idk_streak'] = 0
        with (
            patch.object(app_module.engine, 'posteriors', return_value=raw_probabilities),
            patch.object(app_module.engine, 'best_disambiguating_question', return_value=20) as disambiguating,
        ):
            res = self.client.post('/api/answer', json={'question_id': 19, 'answer': 1.0})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data['action'], 'guess')
        self.assertTrue(data['provisional'])
        self.assertEqual(data['provisional_reason'], 'low_confidence')
        self.assertEqual(data['answered_count'], 20)
        self.assertTrue(data['can_continue'])
        disambiguating.assert_not_called()

    def test_normal_flow_uses_best_question_before_soft_limit(self):
        import app as app_module

        remaining_probability = (1.0 - 0.36 - 0.22) / (len(app_module.engine.fetishes) - 2)
        raw_probabilities = [remaining_probability] * len(app_module.engine.fetishes)
        raw_probabilities[0] = 0.36
        raw_probabilities[1] = 0.22

        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(i): 1.0 for i in range(4)}
            sess['asked'] = list(range(5))
            sess['idk_streak'] = 0
        with (
            patch.object(app_module.engine, 'posteriors', return_value=raw_probabilities),
            patch.object(app_module.engine, 'best_question', return_value=5) as best_question,
            patch.object(app_module.engine, 'best_disambiguating_question', return_value=6) as disambiguating,
        ):
            res = self.client.post('/api/answer', json={'question_id': 4, 'answer': 1.0})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data['action'], 'question')
        self.assertEqual(data['question_id'], 5)
        self.assertEqual(data.get('progress_message'), 'かなり見えてきました')
        best_question.assert_called_once()
        disambiguating.assert_not_called()

    def test_high_raw_confidence_does_not_guess_before_minimum_questions(self):
        import app as app_module

        raw_probabilities = [0.0] * len(app_module.engine.fetishes)
        raw_probabilities[0] = 0.90
        raw_probabilities[1] = 0.10
        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(i): 1.0 for i in range(4)}
            sess['asked'] = list(range(5))
            sess['idk_streak'] = 0
        with (
            patch.object(app_module.engine, 'posteriors', return_value=raw_probabilities),
            patch.object(app_module.engine, 'best_question', return_value=5),
        ):
            response = self.client.post('/api/answer', json={'question_id': 4, 'answer': 1.0})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['action'], 'question')
        with self.client.session_transaction() as sess:
            self.assertEqual(sess['last_stopping_assessment']['reason'], 'minimum_questions')

    def test_stable_raw_leader_can_finish_before_hard_limit(self):
        import app as app_module

        raw_probabilities = [0.0] * len(app_module.engine.fetishes)
        raw_probabilities[0] = 0.06
        raw_probabilities[1] = 0.03
        for index in range(2, 92):
            raw_probabilities[index] = 0.91 / 90
        top_id = app_module.engine.fetishes[0]['id']
        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(i): 1.0 for i in range(19)}
            sess['asked'] = list(range(20))
            sess['idk_streak'] = 0
            sess['confidence_history'] = [{'top_id': top_id}] * 3
        with patch.object(app_module.engine, 'posteriors', return_value=raw_probabilities):
            response = self.client.post('/api/answer', json={'question_id': 19, 'answer': 1.0})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['action'], 'guess')
        with self.client.session_transaction() as sess:
            self.assertEqual(sess['last_stopping_assessment']['reason'], 'stable_leader')

    def test_strong_diversity_boost_does_not_manufacture_stopping_confidence(self):
        import app as app_module

        start = self._start()
        raw_probabilities = [0.007] * len(app_module.engine.fetishes)
        raw_probabilities[0] = 0.009
        raw_probabilities[1] = 0.008

        def production_like_scores(_engine, probs, ranked):
            return {
                index: {
                    'raw_probability': float(probs[index]),
                    'factor': 92.2381,
                    'adjusted_score': 0.864 if index == 0 else 0.72,
                }
                for index in ranked
            }

        next_question = next(
            question_id
            for question_id in range(len(app_module.engine.questions))
            if question_id != start['question_id']
        )
        with (
            patch.object(app_module.engine, 'posteriors', return_value=raw_probabilities),
            patch.object(app_module.engine, 'best_question', return_value=next_question),
            patch(
                'services.game_context.result_exposure.adjusted_scores', side_effect=production_like_scores
            ) as adjusted_scores,
        ):
            response = self.client.post(
                '/api/answer',
                json={'question_id': start['question_id'], 'answer': 0},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['action'], 'question')
        self.assertEqual(response.get_json()['question_id'], next_question)
        adjusted_scores.assert_not_called()

    def test_answer_progress_ignores_excluded_raw_top_candidate(self):
        import app as app_module

        raw_probabilities = [0.01] * len(app_module.engine.fetishes)
        raw_probabilities[0] = 0.90
        raw_probabilities[1] = 0.36
        raw_probabilities[2] = 0.22

        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(i): 1.0 for i in range(4)}
            sess['asked'] = list(range(5))
            sess['idk_streak'] = 0
            sess['exclude_ids'] = [app_module.engine.fetishes[0]['id']]
        with (
            patch.object(app_module.engine, 'posteriors', return_value=raw_probabilities),
            patch.object(app_module.engine, '_best_question_with_exclusions', return_value=5) as best_question,
        ):
            res = self.client.post('/api/answer', json={'question_id': 4, 'answer': 1.0})

        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data['action'], 'question')
        self.assertEqual(data['question_id'], 5)
        self.assertEqual(data.get('progress_message'), 'かなり見えてきました')
        best_question.assert_called_once()

    def test_progress_message_for_close_candidates(self):
        import app as app_module

        raw_probabilities = [0.001] * len(app_module.engine.fetishes)
        raw_probabilities[0] = 0.42
        raw_probabilities[1] = 0.39

        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(i): 1.0 for i in range(2)}
            sess['asked'] = [0, 1, 2]
            sess['idk_streak'] = 0
        with (
            patch.object(app_module.engine, 'posteriors', return_value=raw_probabilities),
            patch.object(app_module.engine, 'best_question', return_value=3),
        ):
            res = self.client.post('/api/answer', json={'question_id': 2, 'answer': 1.0})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data['action'], 'question')
        self.assertEqual(data.get('progress_message'), '候補が2つに割れています')

    def test_hard_limit_forces_guess_even_when_low_confidence(self):
        import app as app_module

        raw_probabilities = [0.001] * len(app_module.engine.fetishes)
        raw_probabilities[0] = 0.50
        raw_probabilities[1] = 0.45

        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {str(i): 1.0 for i in range(29)}
            sess['asked'] = list(range(30))
            sess['idk_streak'] = 0
        with patch.object(app_module.engine, 'posteriors', return_value=raw_probabilities):
            res = self.client.post('/api/answer', json={'question_id': 29, 'answer': 1.0})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()['action'], 'guess')

    def test_idk_recovery_api_marks_explicit_same_axis_fallback(self):
        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['answers'] = {'0': 0, '1': 0, '2': 0}
            sess['asked'] = [0, 1, 2, 3]
            sess['idk_streak'] = 3
            sess['idk_recovery_count'] = 0
        recovery = {'question_id': 4, 'fallback': True, 'avoided_axes': ['abstract']}
        with patch('services.question_selection.idk_recovery_selection', return_value=recovery):
            response = self.client.post(
                '/api/answer',
                json={'question_id': 3, 'answer': 0, 'answer_request_id': 'answer_idk_fallback_001'},
            )

        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data['question_id'], 4)
        self.assertTrue(data['recovery_fallback'])

    def test_idk_changes_posteriors(self):
        """わからない回答が事後確率に影響を与えること（完全スキップではない）。"""
        from app import engine as app_engine

        probs_empty = app_engine.posteriors({})
        probs_idk = app_engine.posteriors({'0': 0.0, '1': 0.0, '2': 0.0})
        self.assertFalse(all(abs(a - b) < 1e-9 for a, b in zip(probs_empty, probs_idk)))

    def test_effective_threshold_raised_in_close_race(self):
        """接戦時（gap_ratio<1.8 かつ count<10）は effective_thr が guess_thr より高いこと。"""
        guess_thr = 0.75
        # 接戦ケース
        gap_ratio, count = 1.5, 5
        eff = guess_thr if (gap_ratio >= 1.8 or count >= 10) else min(guess_thr + 0.10, 0.90)
        self.assertGreater(eff, guess_thr)
        # gap が十分広い場合は変わらない
        gap_ratio2 = 2.0
        eff2 = guess_thr if (gap_ratio2 >= 1.8 or count >= 10) else min(guess_thr + 0.10, 0.90)
        self.assertEqual(eff2, guess_thr)

    def test_session_persists_across_requests(self):
        """start → answer で answered question が引き継がれること。"""
        start = self._start()
        q = start['question_id']
        res = self.client.post('/api/answer', json={'question_id': q, 'answer': 1.0})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn(data.get('action'), ('question', 'guess'))

    def test_resume_replays_answers(self):
        start = self._start()
        q = start['question_id']
        self.client.post('/api/answer', json={'question_id': q, 'answer': 1.0})
        pairs = [{'q_id': q, 'answer': 1.0}]
        res = self.client.post('/api/resume', json={'pairs': pairs, 'exclude_ids': [0, 1]})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn(data.get('action'), ('question', 'guess'))
        with self.client.session_transaction() as session:
            self.assertEqual(session['exclude_ids'], [0, 1])

    def test_invalid_resume_is_rejected_without_changing_current_session(self):
        with self.client.session_transaction() as session:
            session['started'] = True
            session['completed'] = False
            session['answers'] = {'2': -0.5}
            session['asked'] = [2, 4]
            session['exclude_ids'] = [7]
            session['sentinel'] = 'keep'
            original = dict(session)

        response = self.client.post(
            '/api/resume',
            json={'pairs': [{'q_id': 0, 'answer': 1}, {'q_id': 999999, 'answer': -1}]},
        )

        self.assertEqual(response.status_code, 400)
        with self.client.session_transaction() as session:
            self.assertEqual(dict(session), original)

    def test_invalid_resume_exclusions_are_rejected_before_session_changes(self):
        with self.client.session_transaction() as session:
            session['started'] = True
            session['answers'] = {'1': 1}
            session['sentinel'] = 'keep'
            original = dict(session)

        response = self.client.post('/api/resume', json={'pairs': [], 'exclude_ids': [0] * 257})

        self.assertEqual(response.status_code, 400)
        with self.client.session_transaction() as session:
            self.assertEqual(dict(session), original)

    def test_resume_empty_pairs_returns_first_question(self):
        from app import engine as app_engine

        before = app_engine.get_stats().get('start_count', 0)
        with patch(
            'services.gameplay_events.safe_record_event',
            side_effect=lambda event_name, **fields: {'event_name': event_name, **fields},
        ) as record:
            res = self.client.post('/api/resume', json={'pairs': []})
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data.get('action'), 'question')
        self.assertIn('question_id', data)
        self.assertEqual(app_engine.get_stats().get('start_count', 0), before)
        self.assertTrue(
            any(
                call.args == ('resume_started',) and call.kwargs.get('answered_count') == 0
                for call in record.call_args_list
            )
        )

    def test_resume_with_answers_counts_as_start_source(self):
        from app import engine as app_engine

        before = app_engine.get_stats().get('start_count', 0)
        res = self.client.post('/api/resume', json={'pairs': [{'q_id': 0, 'answer': 1.0}]})
        self.assertEqual(res.status_code, 200)
        self.assertGreater(app_engine.get_stats().get('start_count', 0), before)

    def test_continue_without_more_questions_preserves_result_and_feedback(self):
        from app import engine as app_engine

        with self.client.session_transaction() as session:
            session['completed'] = True
            session['last_guess_fetish_id'] = 0
            session['last_guess_compound_ids'] = []
            session['provisional_result'] = True
            before = dict(session)

        with patch.object(app_engine, 'best_question', return_value=None):
            response = self.client.post('/api/continue')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['status'], 'no_question')
        with self.client.session_transaction() as session:
            self.assertEqual(dict(session), before)

        feedback = self.client.post('/api/confirm', json={'correct': True, 'fetish_id': 0})
        self.assertEqual(feedback.status_code, 200)
        self.assertEqual(feedback.get_json()['status'], 'learned')

    def test_continue_after_guess(self):
        self._force_guess()
        res = self.client.post('/api/continue')
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIn(data.get('action'), ('question',))

    def test_guess_logs_compound_candidates_as_guessed(self):
        from app import engine as app_engine

        old_compound = app_engine.config.get('compound_ratio')
        old_triple = app_engine.config.get('triple_ratio')
        try:
            app_engine.config['compound_ratio'] = 0.0
            app_engine.config['triple_ratio'] = 0.0
            data = self._force_guess()
            compound_ids = [item['fetish_id'] for item in data.get('compound', [])]
            self.assertTrue(compound_ids)
            log = app_engine.get_fetish_log()
            for fetish_id in {data['fetish_id']} | set(compound_ids):
                self.assertGreaterEqual(log.get(fetish_id, {}).get('guessed', 0), 1)
        finally:
            if old_compound is None:
                app_engine.config.pop('compound_ratio', None)
            else:
                app_engine.config['compound_ratio'] = old_compound
            if old_triple is None:
                app_engine.config.pop('triple_ratio', None)
            else:
                app_engine.config['triple_ratio'] = old_triple

    def test_start_returns_axis(self):
        res = self.client.post('/api/start')
        d = res.get_json()
        self.assertIn('axis', d)
        self.assertIn(d['axis'], ('content', 'abstract', 'personality', None))

    def test_start_increments_start_count(self):
        from app import engine as app_engine

        before = app_engine.get_stats().get('start_count', 0)
        res = self.client.post('/api/start')
        self.assertEqual(res.status_code, 200)
        after = app_engine.get_stats().get('start_count', 0)
        self.assertGreater(after, before)

    def test_dropoff_records_answered_count_once_before_completion(self):
        from app import engine as app_engine

        self.client.post('/api/start')
        with self.client.session_transaction() as sess:
            sess['answers'] = {'1': 1.0, '2': -1.0}
            sess['started'] = True
            sess['completed'] = False
            sess['dropoff_recorded'] = False
        with patch.object(app_engine, 'log_dropoff') as recorder:
            res = self.client.post('/api/dropoff', json={'answered_count': 2})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()['status'], 'ok')
            recorder.assert_called_once_with(2)
            res2 = self.client.post('/api/dropoff', json={'answered_count': 2})
            self.assertEqual(res2.status_code, 200)
            self.assertEqual(res2.get_json()['status'], 'ignored')
            recorder.assert_called_once()

    def test_pagehide_after_completion_finalizes_summary_without_dropoff_learning(self):
        from app import engine as app_engine

        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['completed'] = True
            sess['answers'] = {'1': 1.0}
            sess['dropoff_recorded'] = False
        with patch.object(app_engine, 'log_dropoff') as recorder:
            res = self.client.post('/api/dropoff', json={'answered_count': 1})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.get_json()['status'], 'ok')
            self.assertTrue(res.get_json()['completed'])
            recorder.assert_not_called()
        with self.client.session_transaction() as sess:
            self.assertNotIn('_gameplay_summary_v2', sess)

    def test_answer_returns_axis(self):
        self._start()
        res = self.client.post('/api/start')
        q = res.get_json()['question_id']
        res2 = self.client.post('/api/answer', json={'question_id': q, 'answer': 1.0})
        d = res2.get_json()
        if d.get('action') == 'question':
            self.assertIn('axis', d)

    def test_fetish_history_endpoint(self):
        from app import engine as app_engine

        headers = self._admin_headers()
        fid = app_engine.fetishes[0]['id']
        res = self.client.get(f'/api/admin/fetish_history/{fid}', headers=headers)
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, list)
        self.assertTrue(all('date' in r and 'correct' in r and 'wrong' in r for r in data))

    def test_answer_returns_hint_when_focused(self):
        from app import engine as app_engine

        # Patch config to low focus_threshold so hint fires easily
        orig = app_engine.config.get('focus_threshold', 0.40)
        try:
            app_engine.config['focus_threshold'] = 0.01
            self._start()
            res = self.client.post('/api/start')
            q = res.get_json()['question_id']
            resp = self.client.post('/api/answer', json={'question_id': q, 'answer': 1.0})
            d = resp.get_json()
            if d.get('action') == 'question':
                self.assertIn('hint', d)
        finally:
            app_engine.config['focus_threshold'] = orig
