import json
import os
import threading
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from engine import question_selection as engine_question_selection
from services import event_store
from services.csv_safety import csv_text
from storage import data_path

_ALLOWED_EVENTS = {
    'question_shown',
    'question_answered',
    'question_dropoff',
    'question_result_contribution',
    'question_feedback_learned',
}
_MAX_LOG_BYTES = 5 * 1024 * 1024
_LOCK = threading.Lock()


ANSWER_BUCKETS = {
    1.0: 'yes',
    0.5: 'yes',
    0.0: 'unknown',
    -0.5: 'no',
    -1.0: 'no',
}


def _now_iso(now_fn=None):
    now = now_fn() if now_fn else datetime.now(timezone.utc)
    if hasattr(now, 'astimezone'):
        now = now.astimezone(timezone.utc)
    return now.isoformat(timespec='seconds')


def _clean_text(value, limit):
    text = str(value or '').strip().replace('\r', ' ').replace('\n', ' ')
    return text[:limit]


def _clean_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clean_float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def event_log_path(environ=None):
    environ = environ or os.environ
    return environ.get('QUESTION_EVENT_LOG_PATH') or data_path('question_events.jsonl')


def build_event(
    event_name,
    *,
    question_id=None,
    question_text='',
    category='',
    axis='',
    answer=None,
    result_name='',
    result_rank=None,
    answered_count=None,
    feedback_kind='',
    target_count=None,
    discrimination=None,
    now_fn=None,
):
    event_name = _clean_text(event_name, 48)
    if event_name not in _ALLOWED_EVENTS:
        raise ValueError('unknown question event')
    event = {
        'timestamp': _now_iso(now_fn),
        'event_name': event_name,
    }
    q_id = _clean_int(question_id)
    if q_id is not None:
        event['question_id'] = q_id
    text = _clean_text(question_text, 120)
    if text:
        event['question_text'] = text
    category = _clean_text(category, 32)
    if category:
        event['category'] = category
    axis = _clean_text(axis, 32)
    if axis:
        event['axis'] = axis
    answer_value = _clean_float(answer)
    if answer_value is not None:
        event['answer'] = answer_value
        event['answer_bucket'] = ANSWER_BUCKETS.get(answer_value, 'unknown')
    result_name = _clean_text(result_name, 80)
    if result_name:
        event['result_name'] = result_name
    rank = _clean_int(result_rank)
    if rank is not None:
        event['result_rank'] = rank
    count = _clean_int(answered_count)
    if count is not None:
        event['answered_count'] = max(0, count)
    feedback_kind = _clean_text(feedback_kind, 24)
    if feedback_kind:
        event['feedback_kind'] = feedback_kind
    targets = _clean_int(target_count)
    if targets is not None:
        event['target_count'] = max(0, targets)
    disc = _clean_float(discrimination)
    if disc is not None:
        event['discrimination'] = round(max(0.0, disc), 6)
    return event


def _append_event(event, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _LOCK:
        if os.path.exists(path) and os.path.getsize(path) > _MAX_LOG_BYTES:
            os.replace(path, path + '.1')
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(event, ensure_ascii=False, separators=(',', ':')) + '\n')


def record_event(event_name, *, path=None, environ=None, now_fn=None, **kwargs):
    event = build_event(event_name, now_fn=now_fn, **kwargs)
    if path is None and event_store.enabled(environ):
        try:
            return event_store.record_event('question', event, retention_days=event_store.POSTGRES_RETENTION_DAYS)
        except Exception:
            pass
    _append_event(
        event,
        path or event_log_path(environ),
    )
    return event


def safe_record_event(event_name, *, path=None, environ=None, now_fn=None, **kwargs):
    try:
        return record_event(event_name, path=path, environ=environ, now_fn=now_fn, **kwargs)
    except Exception:
        return None


def storage_status(*, path=None, environ=None):
    if path is None and event_store.enabled(environ):
        return event_store.storage_status('question')
    target = os.path.abspath(path or event_log_path(environ))
    parent = os.path.dirname(target)
    exists = os.path.exists(target)
    parent_exists = os.path.isdir(parent)
    parent_writable = os.access(parent, os.W_OK) if parent_exists else False
    file_writable = os.access(target, os.W_OK) if exists else parent_writable
    return {
        'path': target,
        'parent': parent,
        'exists': exists,
        'parent_exists': parent_exists,
        'parent_writable': bool(parent_writable),
        'file_writable': bool(file_writable),
        'count': event_count(path=target),
        'retention': {'mode': 'size_rotation', 'max_bytes_per_generation': _MAX_LOG_BYTES, 'generations': 2},
    }


def event_count(*, path=None, environ=None):
    if path is None and event_store.enabled(environ):
        try:
            return event_store.event_count('question')
        except Exception:
            return 0
    target = path or event_log_path(environ)
    count = 0
    try:
        with open(target, encoding='utf-8') as file_obj:
            for line in file_obj:
                if line.strip():
                    count += 1
    except OSError:
        return 0
    return count


def _event_local_date(event, timezone_name='Asia/Tokyo'):
    timestamp = str(event.get('timestamp') or '')
    if not timestamp:
        return ''
    try:
        parsed = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
    except ValueError:
        return timestamp[:10]
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        zone = ZoneInfo(timezone_name)
    except Exception:
        zone = timezone.utc
    return parsed.astimezone(zone).date().isoformat()


def _filter_events_by_date(events, target_date=None, timezone_name='Asia/Tokyo'):
    if not target_date:
        return events
    target = str(target_date)[:10]
    return [event for event in events if _event_local_date(event, timezone_name) == target]


def read_events(*, path=None, environ=None, limit=5000):
    limit = max(1, min(int(limit or 5000), 50000))
    if path is None and event_store.enabled(environ):
        try:
            return [
                event
                for event in event_store.read_events('question', limit=limit)
                if event.get('event_name') in _ALLOWED_EVENTS
            ]
        except Exception:
            return []
    path = path or event_log_path(environ)
    rows = deque(maxlen=limit)
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict) and row.get('event_name') in _ALLOWED_EVENTS:
                    rows.append(row)
    except OSError:
        return []
    return list(rows)


def _timestamp_second(event):
    return str(event.get('timestamp') or '')[:19]


def _suspicious_timestamp_keys(events, *, max_events_per_second=30, min_same_answer_events=12, same_answer_ratio=0.95):
    by_second = defaultdict(list)
    for event in events:
        key = _timestamp_second(event)
        if key:
            by_second[key].append(event)
    suspicious = set()
    details = []
    max_events = max(1, int(max_events_per_second or 30))
    min_answers = max(1, int(min_same_answer_events or 12))
    ratio_threshold = max(0.0, min(float(same_answer_ratio or 0.95), 1.0))
    for key, rows in by_second.items():
        reasons = []
        if len(rows) >= max_events:
            reasons.append('timestamp_burst')
        answer_buckets = [row.get('answer_bucket') for row in rows if row.get('event_name') == 'question_answered']
        if len(answer_buckets) >= min_answers:
            bucket_counts = Counter(answer_buckets)
            _bucket, count = bucket_counts.most_common(1)[0]
            if count / len(answer_buckets) >= ratio_threshold:
                reasons.append('same_answer_burst')
        if reasons:
            suspicious.add(key)
            details.append(
                {
                    'timestamp': key,
                    'event_count': len(rows),
                    'answered': len(answer_buckets),
                    'reasons': reasons,
                }
            )
    details.sort(key=lambda row: (-row['event_count'], row['timestamp']))
    return suspicious, details


def _filter_suspicious_events(events, *, exclude_suspicious=True):
    suspicious_keys, details = _suspicious_timestamp_keys(events)
    if not exclude_suspicious or not suspicious_keys:
        return list(events), {
            'suspicious_timestamp_count': len(suspicious_keys),
            'suspicious_event_count': sum(row['event_count'] for row in details),
            'excluded_suspicious_events': 0,
            'suspicious_samples': details[:10],
        }
    filtered = [event for event in events if _timestamp_second(event) not in suspicious_keys]
    excluded = len(events) - len(filtered)
    return filtered, {
        'suspicious_timestamp_count': len(suspicious_keys),
        'suspicious_event_count': excluded,
        'excluded_suspicious_events': excluded,
        'suspicious_samples': details[:10],
    }


def _question_meta(engine, question_id, event=None):
    event = event or {}
    question = {}
    if question_id is not None and 0 <= question_id < len(getattr(engine, 'questions', [])):
        question = engine.questions[question_id]
    text = event.get('question_text') or question.get('text', '')
    category = event.get('category') or question.get('category', '') or 'uncategorized'
    axis = event.get('axis') or question.get('axis', '') or ''
    if not axis:
        question_axis = getattr(engine, '_question_axis', None)
        if callable(question_axis):
            axis = question_axis(question_id) or ''
    return text, category, axis


def event_report(
    engine, *, path=None, environ=None, limit=5000, date=None, timezone_name='Asia/Tokyo', exclude_suspicious=True
):
    effective_limit = max(1, min(int(limit or 5000), 50000))
    if date:
        filtered_events = _filter_events_by_date(
            read_events(path=path, environ=environ, limit=50000),
            target_date=date,
            timezone_name=timezone_name,
        )
        total_available = len(filtered_events)
        raw_events = filtered_events[-effective_limit:]
    else:
        raw_events = read_events(path=path, environ=environ, limit=effective_limit)
        total_available = event_count(path=path, environ=environ)
    events, quality = _filter_suspicious_events(raw_events, exclude_suspicious=exclude_suspicious)
    rows = {}
    category = defaultdict(lambda: Counter({'shown': 0, 'answered': 0, 'yes': 0, 'no': 0, 'unknown': 0, 'dropoff': 0}))
    contribution = defaultdict(lambda: Counter())
    totals = Counter()

    def ensure_row(question_id, event=None):
        question_id = _clean_int(question_id)
        if question_id is None:
            return None
        if question_id not in rows:
            text, cat, axis = _question_meta(engine, question_id, event)
            rows[question_id] = Counter(
                {
                    'question_id': question_id,
                    'shown': 0,
                    'answered': 0,
                    'yes': 0,
                    'no': 0,
                    'unknown': 0,
                    'dropoff': 0,
                    'contribution': 0,
                    'feedback': 0,
                    'positive_feedback': 0,
                    'feedback_targets': 0,
                    'feedback_discrimination_first': None,
                    'feedback_discrimination_latest': None,
                }
            )
            rows[question_id]['question_text'] = text
            rows[question_id]['category'] = cat
            rows[question_id]['axis'] = axis
        return rows[question_id]

    for event in events:
        event_name = event.get('event_name')
        q_id = _clean_int(event.get('question_id'))
        row = ensure_row(q_id, event)
        totals[event_name] += 1
        if row is None:
            continue
        cat = row.get('category') or 'uncategorized'
        if event_name == 'question_shown':
            row['shown'] += 1
            category[cat]['shown'] += 1
        elif event_name == 'question_answered':
            bucket = event.get('answer_bucket') or ANSWER_BUCKETS.get(_clean_float(event.get('answer')), 'unknown')
            if bucket not in ('yes', 'no', 'unknown'):
                bucket = 'unknown'
            row['answered'] += 1
            row[bucket] += 1
            category[cat]['answered'] += 1
            category[cat][bucket] += 1
        elif event_name == 'question_dropoff':
            row['dropoff'] += 1
            category[cat]['dropoff'] += 1
        elif event_name == 'question_result_contribution':
            row['contribution'] += 1
            result_name = event.get('result_name') or '(unknown)'
            contribution[q_id][result_name] += 1
        elif event_name == 'question_feedback_learned':
            row['feedback'] += 1
            if event.get('feedback_kind') == 'positive':
                row['positive_feedback'] += 1
            row['feedback_targets'] += max(1, _clean_int(event.get('target_count'), 1))
            event_disc = _clean_float(event.get('discrimination'))
            if event_disc is not None:
                if row.get('feedback_discrimination_first') is None:
                    row['feedback_discrimination_first'] = event_disc
                row['feedback_discrimination_latest'] = event_disc

    question_stats = {}
    stats_provider = getattr(engine, 'get_question_stats', None)
    if callable(stats_provider):
        try:
            question_stats = {int(item['id']): item for item in stats_provider()}
        except (KeyError, TypeError, ValueError):
            question_stats = {}

    # Cold-start questions must remain visible even before their first event.
    for question_id, question in enumerate(getattr(engine, 'questions', [])):
        stats = question_stats.get(question_id, {})
        if question.get('learning_scale_neutral') or float(stats.get('disc', 1.0)) <= 0.02:
            ensure_row(question_id)

    question_rows = []
    for row in rows.values():
        raw_shown = int(row.get('shown', 0))
        answered = int(row.get('answered', 0))
        shown = max(raw_shown, answered)
        dropoff = int(row.get('dropoff', 0))
        question_rows.append(
            {
                'question_id': row['question_id'],
                'question_text': row.get('question_text', ''),
                'category': row.get('category', 'uncategorized'),
                'axis': row.get('axis', ''),
                'shown': shown,
                'answered': answered,
                'yes': int(row.get('yes', 0)),
                'no': int(row.get('no', 0)),
                'unknown': int(row.get('unknown', 0)),
                'dropoff': dropoff,
                'contribution': int(row.get('contribution', 0)),
                'feedback': int(row.get('feedback', 0)),
                'positive_feedback': int(row.get('positive_feedback', 0)),
                'feedback_targets': int(row.get('feedback_targets', 0)),
                'feedback_discrimination_first': row.get('feedback_discrimination_first'),
                'feedback_discrimination_latest': row.get('feedback_discrimination_latest'),
                'feedback_discrimination_delta': (
                    round(
                        row.get('feedback_discrimination_latest') - row.get('feedback_discrimination_first'),
                        3,
                    )
                    if row.get('feedback_discrimination_first') is not None
                    and row.get('feedback_discrimination_latest') is not None
                    else None
                ),
                'yes_rate': round(row.get('yes', 0) / answered * 100, 1) if answered else 0,
                'no_rate': round(row.get('no', 0) / answered * 100, 1) if answered else 0,
                'unknown_rate': round(row.get('unknown', 0) / answered * 100, 1) if answered else 0,
                'unanswered_rate': round(max(shown - answered, 0) / shown * 100, 1) if shown else 0,
                'dropoff_rate': round(dropoff / shown * 100, 1) if shown else 0,
                'top_results': [
                    {'result_name': name, 'count': count}
                    for name, count in contribution[row['question_id']].most_common(3)
                ],
            }
        )

    cold_start_rows = []
    no_signal_rows = []
    for row in question_rows:
        question_id = row['question_id']
        question = engine.questions[question_id] if 0 <= question_id < len(getattr(engine, 'questions', [])) else {}
        stats = question_stats.get(question_id, {})
        neutral_seed = bool(question.get('learning_scale_neutral'))
        if hasattr(engine, 'matrix') and hasattr(engine, 'fetishes'):
            profile = engine_question_selection.question_signal_profile(engine, question_id)
            disc = float(profile['discrimination'])
            posterior_disc = float(profile['posterior_discrimination'])
            learned_disc = float(profile['learned_discrimination'])
            matrix_feedback = float(profile['learned_feedback'])
            exact_neutral = bool(profile['exact_neutral'])
            mature = bool(profile['mature'])
            needs_review = bool(profile['needs_review'])
        else:
            disc = float(stats.get('disc', 0.0))
            posterior_disc = disc
            learned_disc = disc
            matrix_feedback = float(row['feedback'])
            exact_neutral = disc <= 1e-12
            mature = neutral_seed and disc >= engine_question_selection.COLD_START_MATURE_DISCRIMINATION
            needs_review = (
                neutral_seed
                and matrix_feedback >= engine_question_selection.COLD_START_MIN_FEEDBACK
                and disc < engine_question_selection.COLD_START_REVIEW_DISCRIMINATION
            )
        is_cold_start = neutral_seed
        retired = bool(question.get('retired'))
        legacy_no_signal = not retired and not neutral_seed and question_id in question_stats and exact_neutral
        if not is_cold_start:
            maturity = 'not_applicable'
        elif mature:
            maturity = 'mature'
        elif matrix_feedback < 20:
            maturity = 'collecting'
        elif needs_review:
            maturity = 'needs_review'
        else:
            maturity = 'learning'
        if retired:
            selection_status = 'retired'
        elif legacy_no_signal:
            selection_status = 'legacy_no_signal'
        elif maturity == 'mature':
            selection_status = 'active'
        elif maturity == 'needs_review':
            selection_status = 'cold_start_needs_review'
        elif is_cold_start:
            selection_status = 'cold_start_exploration'
        else:
            selection_status = 'active'
        row.update(
            {
                'discrimination': round(disc, 3),
                'posterior_discrimination': round(posterior_disc, 3),
                'learned_discrimination': round(learned_disc, 3),
                'matrix_weight': float(stats.get('ask_count', 0.0)),
                'matrix_feedback_equivalent': round(matrix_feedback, 3),
                'learning_scale_neutral': neutral_seed,
                'cold_start': is_cold_start,
                'maturity': maturity,
                'legacy_no_signal': legacy_no_signal,
                'selection_status': selection_status,
            }
        )
        if is_cold_start:
            cold_start_rows.append(row)
        if legacy_no_signal:
            no_signal_rows.append(row)

    total_shown = sum(row['shown'] for row in question_rows)
    category_rows = []
    for cat, counts in category.items():
        shown = counts['shown']
        answered = counts['answered']
        category_rows.append(
            {
                'category': cat,
                'shown': shown,
                'answered': answered,
                'yes': counts['yes'],
                'no': counts['no'],
                'unknown': counts['unknown'],
                'dropoff': counts['dropoff'],
                'shown_share': round(shown / total_shown * 100, 1) if total_shown else 0,
                'yes_rate': round(counts['yes'] / answered * 100, 1) if answered else 0,
                'dropoff_rate': round(counts['dropoff'] / shown * 100, 1) if shown else 0,
            }
        )

    relation_attachment_shown = sum(
        row['shown'] for row in category_rows if row['category'] in ('relation', 'attachment')
    )
    relation_attachment_share = round(relation_attachment_shown / total_shown * 100, 1) if total_shown else 0
    warnings = []
    if quality.get('suspicious_timestamp_count'):
        warnings.append(
            {
                'type': 'suspicious_question_event_burst',
                'message': f'同一秒の大量/固定回答らしき question_events を {quality.get("excluded_suspicious_events", 0)} 件、分析対象から除外しました。',
            }
        )
    if total_shown >= 10 and relation_attachment_share >= 55:
        warnings.append(
            {
                'type': 'relation_attachment_bias',
                'message': f'relation/attachment の表示比率が {relation_attachment_share}% です。序盤質問の偏りを確認してください。',
            }
        )

    stalled_cold_start = [row for row in cold_start_rows if row['maturity'] == 'needs_review']
    if stalled_cold_start:
        warnings.append(
            {
                'type': 'cold_start_questions_stalled',
                'message': (
                    f'{len(stalled_cold_start)}件の未学習質問が'
                    f'{engine_question_selection.COLD_START_MIN_FEEDBACK}相当以上のフィードバック後も'
                    '候補間の分離度基準を満たしていません。'
                ),
            }
        )
    if no_signal_rows:
        warnings.append(
            {
                'type': 'legacy_questions_without_signal',
                'message': f'{len(no_signal_rows)}件の既存質問は候補を識別できないため通常選択から除外されます。',
            }
        )

    contribution_rows = sorted(
        [row for row in question_rows if row['contribution'] > 0],
        key=lambda row: (-row['contribution'], -row['shown'], row['question_id']),
    )
    question_rows = sorted(question_rows, key=lambda row: (-row['shown'], -row['answered'], row['question_id']))
    dropoff_rows = sorted(question_rows, key=lambda row: (-row['dropoff_rate'], -row['dropoff'], row['question_id']))
    category_rows = sorted(category_rows, key=lambda row: (-row['shown'], row['category']))

    return {
        'total': len(events),
        'loaded': len(events),
        'raw_loaded': len(raw_events),
        'limit': effective_limit,
        'total_available': total_available,
        'quality': quality,
        'date': str(date)[:10] if date else '',
        'timezone': timezone_name if date else '',
        'metrics': {
            'shown': totals['question_shown'],
            'answered': totals['question_answered'],
            'dropoffs': totals['question_dropoff'],
            'contributions': totals['question_result_contribution'],
            'feedback_learning': totals['question_feedback_learned'],
            'relation_attachment_share': relation_attachment_share,
        },
        'questions': question_rows,
        'dropoff_ranking': dropoff_rows,
        'categories': category_rows,
        'contribution_ranking': contribution_rows,
        'cold_start_questions': sorted(
            cold_start_rows,
            key=lambda row: (
                {'needs_review': 0, 'collecting': 1, 'learning': 2, 'mature': 3}.get(row['maturity'], 9),
                row['question_id'],
            ),
        ),
        'cold_start_summary': {
            'total': len(cold_start_rows),
            'collecting': sum(row['maturity'] == 'collecting' for row in cold_start_rows),
            'learning': sum(row['maturity'] == 'learning' for row in cold_start_rows),
            'mature': sum(row['maturity'] == 'mature' for row in cold_start_rows),
            'needs_review': len(stalled_cold_start),
            'minimum_feedback_for_review': engine_question_selection.COLD_START_MIN_FEEDBACK,
            'mature_discrimination_threshold': engine_question_selection.COLD_START_MATURE_DISCRIMINATION,
            'review_discrimination_threshold': engine_question_selection.COLD_START_REVIEW_DISCRIMINATION,
            'exploration_limit_per_diagnosis': engine_question_selection.COLD_START_EXPLORATION_LIMIT,
        },
        'no_signal_questions': sorted(no_signal_rows, key=lambda row: row['question_id']),
        'no_signal_summary': {
            'total': len(no_signal_rows),
            'selection_status': 'excluded',
        },
        'warnings': warnings,
    }


def question_csv(report):
    fieldnames = [
        'question_id',
        'category',
        'axis',
        'shown',
        'answered',
        'yes',
        'no',
        'unknown',
        'yes_rate',
        'no_rate',
        'unknown_rate',
        'unanswered_rate',
        'dropoff',
        'dropoff_rate',
        'contribution',
        'feedback',
        'positive_feedback',
        'feedback_targets',
        'feedback_discrimination_first',
        'feedback_discrimination_latest',
        'feedback_discrimination_delta',
        'discrimination',
        'matrix_weight',
        'matrix_feedback_equivalent',
        'learning_scale_neutral',
        'cold_start',
        'maturity',
        'legacy_no_signal',
        'selection_status',
        'question_text',
    ]
    return csv_text(report.get('questions', []), fieldnames)


def category_csv(report):
    fieldnames = [
        'category',
        'shown',
        'shown_share',
        'answered',
        'yes',
        'no',
        'unknown',
        'yes_rate',
        'dropoff',
        'dropoff_rate',
    ]
    return csv_text(report.get('categories', []), fieldnames)
