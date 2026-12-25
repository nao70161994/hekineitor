"""Twenty-question continuation and final-result boundaries."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from tests._app_test_support import APITestCase


class TestGameCheckpoint(APITestCase):
    def _checkpoint(self, count=20):
        with self.client.session_transaction() as sess:
            sess['started'] = True
            sess['completed'] = False
            sess['completion_recorded'] = False
            sess['asked'] = list(range(count + 1))
            sess['answers'] = {str(q): (1, -0.5, 0, 0.5, -1)[q % 5] for q in range(count)}
            sess['idk_streak'] = 0
        return {'question_id': count, 'count': count}

    def test_no_manual_reveal_at_twenty_questions(self):
        from app import app, engine

        self._checkpoint(18)
        self.assertFalse(any('/api/preview_result' == rule.rule for rule in app.url_map.iter_rules()))
        with self.client.session_transaction() as sess:
            self.assertFalse(sess['completed'])
            self.assertEqual(len(sess['answers']), 18)
        # Before twenty, a low-evidence transcript continues with a real question.
        with patch.object(engine, 'posteriors', return_value=[1 / len(engine.fetishes)] * len(engine.fetishes)):
            result = self.client.post('/api/answer', json={'question_id': 18, 'answer': 0.5}).get_json()
        self.assertEqual(result['action'], 'question')
        self.assertEqual(result['count'], 19)
        self.assertNotIn('fetish_name', result)

    def test_continue_retry_does_not_skip_the_current_question(self):
        from app import engine

        self._checkpoint(19)
        with self.client.session_transaction() as sess:
            sess['answers']['19'] = 1.0
            sess['completed'] = True
            sess['last_guess_fetish_id'] = 0
            sess['last_guess_compound_ids'] = []
        with patch.object(engine, 'best_question', return_value=20):
            first = self.client.post('/api/continue')
            repeated = self.client.post('/api/continue')
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json(), repeated.get_json())
        self.assertEqual(first.get_json()['question_id'], 20)
        self.assertEqual(first.get_json()['count'], 20)
        with self.client.session_transaction() as sess:
            self.assertEqual(sess['asked'], list(range(21)))

    def test_overtime_rejects_entire_active_result_and_learns_once(self):
        from app import app, engine

        self._checkpoint(19)
        with self.client.session_transaction() as sess:
            sess['answers']['19'] = 1.0
            sess['completed'] = True
            sess['last_guess_fetish_id'] = 0
            sess['last_guess_compound_ids'] = [1]
            sess['result_can_continue'] = True
            original_answers = dict(sess['answers'])
        payload = {'reject_current': True, 'fetish_id': 0, 'compound_ids': [1], 'answered_count': 20}
        for malformed in (
            {**payload, 'compound_ids': []},
            {**payload, 'fetish_id': 2},
            {**payload, 'answered_count': 19},
        ):
            self.assertEqual(self.client.post('/api/continue', json=malformed).status_code, 409)
        cookie = self.client.get_cookie('heki_sid')
        barrier = Barrier(2)

        def reject():
            client = app.test_client()
            client.set_cookie('heki_sid', cookie.value)
            barrier.wait(timeout=10)
            response = client.post('/api/continue', json=payload)
            return response.status_code, response.get_json()

        with (
            patch.object(engine, 'learn_negative', wraps=engine.learn_negative) as learn,
            patch.object(engine, 'log_wrong', wraps=engine.log_wrong) as wrong,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            futures = [pool.submit(reject) for _ in range(2)]
            responses = [future.result(timeout=30) for future in futures]
            self.assertEqual(responses[0], responses[1])
            self.assertEqual(responses[0][0], 200)
            question = responses[0][1]
            self.assertEqual(question['action'], 'question')
            self.assertEqual(question['count'], 20)
            self.assertEqual(question['exclude_ids'], [0, 1])
            self.assertTrue(question['continued'])
            self.assertTrue(question['wrong_feedback_recorded'])
            self.assertEqual(question['overtime_floor'], 20)
            self.assertFalse(question['back_allowed'])
            self.assertEqual(self.client.post('/api/back').get_json()['status'], 'no_history')
            self.assertEqual(learn.call_count, 2)
            for call in learn.call_args_list:
                self.assertEqual(call.args[0], original_answers)
            self.assertEqual(wrong.call_count, 2)
            self.assertEqual(self.client.post('/api/continue', json=payload).get_json(), question)
            pairs = [{'q_id': int(q), 'answer': value} for q, value in original_answers.items()]
            resume = self.client.post('/api/resume', json={'pairs': pairs, 'continuation_pending': True})
            self.assertEqual(resume.get_json(), question)
            self.assertEqual(learn.call_count, 2)
            self.assertEqual(wrong.call_count, 2)
        with self.client.session_transaction() as sess:
            self.assertEqual(sess['answers'], original_answers)
            self.assertEqual(sess['exclude_ids'], [0, 1])
            self.assertFalse(sess['completed'])

    def test_test_play_overtime_never_learns_a_rejected_result(self):
        from app import engine

        self._checkpoint(19)
        with self.client.session_transaction() as sess:
            sess['answers']['19'] = 1.0
            sess['completed'] = True
            sess['last_guess_fetish_id'] = 0
            sess['last_guess_compound_ids'] = []
            sess['result_can_continue'] = True
            sess['heki_test_play_learning_disabled'] = True
        payload = {'reject_current': True, 'fetish_id': 0, 'compound_ids': [], 'answered_count': 20}
        with patch.object(engine, 'learn_negative') as learn, patch.object(engine, 'log_wrong') as wrong:
            response = self.client.post('/api/continue', json=payload)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.get_json()['wrong_feedback_recorded'])
            learn.assert_not_called()
            wrong.assert_not_called()

    def test_overtime_draft_survives_new_session_without_automatic_guess(self):
        pairs = [{'q_id': q, 'answer': 0.5} for q in range(20)]
        response = self.client.post(
            '/api/resume', json={'pairs': pairs, 'exclude_ids': [0, 1], 'continued': True, 'overtime_floor': 20}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['action'], 'question')
        with self.client.session_transaction() as sess:
            self.assertTrue(sess['continued'])
            self.assertEqual(sess['exclude_ids'], [0, 1])
            self.assertEqual(sess['overtime_floor'], 20)
        self.assertFalse(response.get_json()['back_allowed'])

    def test_weak_hard_limit_has_provisional_label_and_no_extra_question(self):
        from app import engine

        data = self._checkpoint(29)
        with patch.object(engine, 'posteriors', return_value=[1 / len(engine.fetishes)] * len(engine.fetishes)):
            response = self.client.post('/api/answer', json={'question_id': data['question_id'], 'answer': 0.5})
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result['action'], 'guess')
        self.assertTrue(result['provisional'])
        self.assertEqual(result['provisional_reason'], 'low_confidence')
        self.assertFalse(result['can_continue'])
        self.assertEqual(self.client.post('/api/continue').get_json()['status'], 'no_question')
        with self.client.session_transaction() as sess:
            self.assertEqual(len(sess['answers']), 30)


if __name__ == '__main__':
    unittest.main()
