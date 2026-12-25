from services.share import clean_probability, result_share_text


def posteriors(engine, answers):
    return engine.posteriors(answers)


def top_guess(engine, answers, n=1):
    return engine.top_guess(answers, n=n)


def answer_contributions(engine, answers, fetish_idx, top_n=3):
    return engine.get_answer_contributions(answers, fetish_idx, top_n=top_n)


def compute_guess(ctx, answers):
    """Build diagnosis response without changing Engine state."""
    engine = ctx.engine
    probs = posteriors(engine, answers)
    exclude_ids = set(ctx.session.get('exclude_ids', []))
    raw_ranked = sorted(range(len(probs)), key=lambda i: probs[i], reverse=True)
    ranked = list(raw_ranked)
    score_details = {
        index: {'raw_probability': float(probs[index]), 'factor': 1.0, 'adjusted_score': float(probs[index])}
        for index in ranked
    }
    adjusted_score_provider = getattr(ctx, 'adjusted_score_provider', None)
    if callable(adjusted_score_provider):
        score_details = adjusted_score_provider(probs, ranked)

    def ranking_score(index):
        details = score_details.get(index, {})
        value = details.get('ranking_score')
        if value is None:
            value = details.get('adjusted_score', float(probs[index]))
        return float(value or 0.0)

    if callable(adjusted_score_provider):
        # Stable sort keeps the original raw rank for equal adjusted scores.
        ranked = sorted(ranked, key=ranking_score, reverse=True)
    if exclude_ids:
        eligible = [i for i in ranked if engine.fetishes[i]['id'] not in exclude_ids]
        if eligible:
            ranked = eligible
        else:
            # All-excluded retries intentionally fall back to the full catalog.
            exclude_ids = set()
    best_i = ranked[0]
    best_scores = score_details.get(
        best_i, {'raw_probability': float(probs[best_i]), 'factor': 1.0, 'adjusted_score': float(probs[best_i])}
    )
    best_p = ranking_score(best_i)
    best_display_p = float(best_scores.get('adjusted_score') or 0.0)
    best_f = engine.fetishes[best_i]
    best_db = best_f['id']

    compound_ratio = engine.config.get('compound_ratio', ctx.compound_ratio)
    triple_ratio = engine.config.get('triple_ratio', ctx.triple_ratio)
    compound = []
    compound_db_ids = set()
    if len(ranked) > 1 and ranking_score(ranked[1]) >= best_p * compound_ratio:
        candidate = engine.fetishes[ranked[1]]
        candidate_scores = score_details.get(
            ranked[1],
            {'raw_probability': float(probs[ranked[1]]), 'factor': 1.0, 'adjusted_score': float(probs[ranked[1]])},
        )
        compound.append(
            {
                'fetish_id': candidate['id'],
                'fetish_name': candidate['name'],
                'probability': round(float(candidate_scores.get('adjusted_score') or 0.0) * 100, 1),
                'raw_probability': round(float(candidate_scores.get('raw_probability') or 0.0) * 100, 1),
                'diversity_factor': round(float(candidate_scores.get('factor') or 1.0), 4),
                'fetish_desc': candidate.get('desc', ''),
                'reasons': engine.get_answer_contributions(answers, ranked[1]),
            }
        )
        compound_db_ids.add(candidate['id'])
        if len(ranked) > 2 and ranking_score(ranked[2]) >= best_p * triple_ratio:
            candidate = engine.fetishes[ranked[2]]
            candidate_scores = score_details.get(
                ranked[2],
                {'raw_probability': float(probs[ranked[2]]), 'factor': 1.0, 'adjusted_score': float(probs[ranked[2]])},
            )
            compound.append(
                {
                    'fetish_id': candidate['id'],
                    'fetish_name': candidate['name'],
                    'probability': round(float(candidate_scores.get('adjusted_score') or 0.0) * 100, 1),
                    'raw_probability': round(float(candidate_scores.get('raw_probability') or 0.0) * 100, 1),
                    'diversity_factor': round(float(candidate_scores.get('factor') or 1.0), 4),
                    'fetish_desc': candidate.get('desc', ''),
                    'reasons': engine.get_answer_contributions(answers, ranked[2]),
                }
            )
            compound_db_ids.add(candidate['id'])

    threshold = max(best_p * ctx.profile_min_ratio, ctx.profile_min_prob)
    profile = []
    for fetish_index in ranked[1:]:
        fetish = engine.fetishes[fetish_index]
        if fetish['id'] == best_db or fetish['id'] in compound_db_ids:
            continue
        candidate_scores = score_details.get(
            fetish_index,
            {
                'raw_probability': float(probs[fetish_index]),
                'factor': 1.0,
                'adjusted_score': float(probs[fetish_index]),
            },
        )
        candidate_rank_score = ranking_score(fetish_index)
        adjusted_score = float(candidate_scores.get('adjusted_score') or 0.0)
        if candidate_rank_score >= threshold:
            profile.append(
                {
                    'fetish_id': fetish['id'],
                    'fetish_name': fetish['name'],
                    'probability': round(adjusted_score * 100, 1),
                    'raw_probability': round(float(candidate_scores.get('raw_probability') or 0.0) * 100, 1),
                    'diversity_factor': round(float(candidate_scores.get('factor') or 1.0), 4),
                }
            )

    related_seen = {item['fetish_id'] for item in profile} | compound_db_ids | {best_db} | exclude_ids
    related = []
    for source_db_id in [best_db] + list(compound_db_ids):
        for relation in engine.get_related(source_db_id):
            if relation['fetish_id'] not in related_seen:
                related.append(relation)
                related_seen.add(relation['fetish_id'])

    top_chart = []
    for fetish_index in ranked[:5]:
        fetish = engine.fetishes[fetish_index]
        candidate_scores = score_details.get(
            fetish_index,
            {
                'raw_probability': float(probs[fetish_index]),
                'factor': 1.0,
                'adjusted_score': float(probs[fetish_index]),
            },
        )
        top_chart.append(
            {
                'fetish_id': fetish['id'],
                'fetish_name': fetish['name'],
                'probability': round(float(candidate_scores.get('adjusted_score') or 0.0) * 100, 1),
                'raw_probability': round(float(candidate_scores.get('raw_probability') or 0.0) * 100, 1),
                'diversity_factor': round(float(candidate_scores.get('factor') or 1.0), 4),
            }
        )

    seen_titles = set()
    cross_works: list[object] = []
    merged_works: list[object] = []
    cross_recommendations: list[dict[str, object]] = []
    merged_recommendations: list[dict[str, object]] = []

    def fetish_works(fetish_id):
        provider = getattr(engine, 'get_recommended_works', None)
        if callable(provider):
            return provider(fetish_id)
        fetish_index = engine.index_of(fetish_id) if hasattr(engine, 'index_of') else None
        if fetish_index is None:
            fetish_index = next(
                (index for index, fetish in enumerate(engine.fetishes) if fetish.get('id') == fetish_id), None
            )
        return engine.fetishes[fetish_index].get('works', []) if fetish_index is not None else []

    def recommendation_reason(work, source_names, *, is_cross):
        if isinstance(work, dict):
            supplied = str(work.get('recommendation_reason') or '').strip()
            if supplied:
                return supplied
            context_label = str(work.get('context_label') or '').strip()
        else:
            context_label = ''
        title = ctx.work_title(work)
        quoted_sources = '」と「'.join(source_names)
        source_text = f'「{quoted_sources}」'
        if is_cross:
            match_text = f'{source_text}の組み合わせ'
        else:
            match_text = f'今回強く表れた{source_text}の要素'
        context_text = f'{context_label}として、' if context_label else ''
        return f'「{title}」は、{context_text}{match_text}を楽しめる作品として選びました。'

    def add_work(work, target, recommendations, source_names, *, is_cross=False):
        title = ctx.work_title(work)
        if title and title not in seen_titles:
            seen_titles.add(title)
            target.append(work)
            recommendations.append(
                {
                    'work': work,
                    'reason': recommendation_reason(work, source_names, is_cross=is_cross),
                }
            )

    if compound:
        for item in compound:
            for work in ctx.get_compound_works(best_db, item['fetish_id']):
                add_work(
                    work,
                    cross_works,
                    cross_recommendations,
                    [best_f['name'], item['fetish_name']],
                    is_cross=True,
                )
        compound_ids = [item['fetish_id'] for item in compound]
        compound_names = {item['fetish_id']: item['fetish_name'] for item in compound}
        for i in range(len(compound_ids)):
            for j in range(i + 1, len(compound_ids)):
                for work in ctx.get_compound_works(compound_ids[i], compound_ids[j]):
                    add_work(
                        work,
                        cross_works,
                        cross_recommendations,
                        [compound_names[compound_ids[i]], compound_names[compound_ids[j]]],
                        is_cross=True,
                    )

    for work in fetish_works(best_db):
        add_work(work, merged_works, merged_recommendations, [best_f['name']])
    for item in compound:
        candidate_index = engine.index_of(item['fetish_id'])
        if candidate_index is not None:
            for work in fetish_works(item['fetish_id']):
                add_work(work, merged_works, merged_recommendations, [item['fetish_name']])

    result_db_ids = {best_db} | compound_db_ids
    runner_i = next(
        (index for index in ranked if engine.fetishes[index]['id'] not in result_db_ids),
        None,
    )
    runner_up = None
    contrastive_reasons = []
    if runner_i is not None:
        runner_details = score_details.get(runner_i, {})
        runner_score = float(runner_details.get('adjusted_score', probs[runner_i]) or 0.0)
        runner_up = {
            'fetish_id': engine.fetishes[runner_i]['id'],
            'fetish_name': engine.fetishes[runner_i]['name'],
            'probability': round(runner_score * 100, 1),
            'gap_points': round(max(0.0, best_display_p - runner_score) * 100, 1),
        }
        contrast_provider = getattr(engine, 'get_contrastive_answer_contributions', None)
        if callable(contrast_provider):
            contrastive_reasons = contrast_provider(answers, best_i, runner_i)

    result_names = [best_f['name']] + [item['fetish_name'] for item in compound]
    compound_explanation = (
        '「' + '」と「'.join(result_names) + '」の回答傾向が同時に強く表れました。' if compound else ''
    )
    work_recommendations = cross_recommendations + merged_recommendations

    return {
        'action': 'guess',
        'fetish_id': best_db,
        'fetish_name': best_f['name'],
        'fetish_desc': best_f['desc'],
        'probability': round(best_display_p * 100, 1),
        'raw_probability': round(float(best_scores.get('raw_probability') or 0.0) * 100, 1),
        'diversity_factor': round(float(best_scores.get('factor') or 1.0), 4),
        'compound': compound,
        'profile': profile,
        'related': related,
        'top_chart': top_chart,
        'reasons': engine.get_answer_contributions(answers, best_i),
        'runner_up': runner_up,
        'contrastive_reasons': contrastive_reasons,
        'compound_explanation': compound_explanation,
        'work_recommendations': work_recommendations,
        'works': merged_works,
        'cross_works': cross_works,
    }


def _record_result_contributions(ctx, result):
    recorder = getattr(ctx, 'record_question_event', None)
    if not recorder:
        return
    for rank, item in enumerate(result.get('reasons', [])[:5], start=1):
        question_id = item.get('q_id') if isinstance(item, dict) else None
        answer = None
        if isinstance(item, dict):
            answer = item.get('answer')
            if answer is None:
                answer = item.get('ans')
        recorder(
            'question_result_contribution',
            question_id=question_id,
            result_name=result.get('fetish_name', ''),
            result_rank=rank,
            answer=answer,
        )


def make_guess(ctx, answers):
    result = compute_guess(ctx.inference_context(), answers)
    share_name = ' × '.join([result['fetish_name']] + [item['fetish_name'] for item in result.get('compound', [])])
    share_probability = clean_probability(result.get('probability'))
    share_description = '\n'.join(
        value
        for value in [result.get('fetish_desc', '')]
        + [item.get('fetish_desc', '') for item in result.get('compound', [])]
        if value
    )
    if ctx.session.get('provisional_result'):
        result.update(
            {
                'provisional': True,
                'certainty': 'provisional',
                'provisional_reason': ctx.session.get('provisional_reason') or 'insufficient_information',
                'provisional_message': {
                    'low_confidence': '最後まで候補が近かったよ。断定はできないけれど、今の答えから見える候補だよ。',
                    'question_pool_exhausted': '今の答えから見える候補だよ。これ以上は絞り込めなかったよ。',
                }.get(
                    ctx.session.get('provisional_reason'),
                    'まだ手がかりが少ないよ。今の回答から見える暫定候補だよ。',
                ),
            }
        )
    result['continued'] = bool(ctx.session.get('continued'))
    result['answered_count'] = len(answers)
    result['can_continue'] = bool(ctx.session.get('result_can_continue', True))
    result['share_text'] = result_share_text(
        share_name, share_probability, provisional=result.get('provisional') is True
    )
    analytics_disabled = bool(getattr(ctx, 'learning_disabled', lambda: False)())
    if not analytics_disabled and not ctx.session.get('completion_recorded'):
        ctx.engine.increment_play_count()
    ctx.session['completion_recorded'] = True
    ctx.session['last_guess_fetish_id'] = result['fetish_id']
    ctx.session['last_guess_compound_ids'] = [item['fetish_id'] for item in result.get('compound', [])]
    ctx.session['last_share_result'] = {
        'name': share_name,
        'probability': share_probability,
        'desc': share_description[:120],
        'share_text': result['share_text'],
        'provisional': result.get('provisional') is True,
    }
    ctx.session.pop('feedback_status', None)
    ctx.session.pop('last_finalize_added', None)
    ctx.session['completed'] = True
    gameplay_recorder = getattr(ctx, 'record_gameplay_event', None)
    if not analytics_disabled and callable(gameplay_recorder):
        gameplay_recorder(
            'result_shown',
            source='result',
            outcome='success',
            result_id=result.get('fetish_id'),
            answered_count=len(answers),
        )
    ctx.mark_guess_quality(ctx.engine, ctx.session, answers, ctx.soft_max_questions)
    if not analytics_disabled:
        _record_result_contributions(ctx, result)
    record_result_exposure = getattr(ctx, 'record_result_exposure', None)
    if not analytics_disabled and callable(record_result_exposure):
        record_result_exposure(
            result['fetish_id'],
            result.get('fetish_name', ''),
            result.get('probability'),
            rank=1,
        )
        guessed_ids = {result['fetish_id']} | {item['fetish_id'] for item in result.get('compound', [])}
        for rank, item in enumerate(result.get('compound', []), start=2):
            record_result_exposure(
                item.get('fetish_id'),
                item.get('fetish_name', ''),
                item.get('probability'),
                rank=rank,
            )
        for chart_rank, item in enumerate(result.get('top_chart', []), start=1):
            if item.get('fetish_id') in guessed_ids:
                continue
            record_result_exposure(
                item.get('fetish_id'),
                item.get('fetish_name', ''),
                item.get('probability'),
                rank=100 + chart_rank,
                source='top_chart',
            )
    guessed_ids = {result['fetish_id']} | {item['fetish_id'] for item in result.get('compound', [])}
    if not analytics_disabled:
        for fetish_id in guessed_ids:
            ctx.engine.log_guessed(fetish_id)
    return ctx.jsonify(result)
