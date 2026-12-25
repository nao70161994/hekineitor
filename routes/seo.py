import html as _html
import urllib.parse

from flask import Blueprint

from services import share, share_links

FETISH_CATEGORY_LABELS = {
    'role': '役割',
    'relation': '関係性',
    'attachment': '執着',
    'tone': '雰囲気',
    'world': '世界観',
    'attribute': '属性',
    'value': '価値観',
    'aesthetic': '美学',
}


def _dominant_fetish_category(engine, fetish_index):
    scores = {category: 0.0 for category in FETISH_CATEGORY_LABELS}
    for question_index in range(len(engine.questions)):
        category = engine._question_category(question_index)
        if category not in scores:
            continue
        scores[category] += abs(engine._prob(fetish_index, question_index) - 0.5)
    category = max(scores, key=scores.get)
    return category, FETISH_CATEGORY_LABELS[category]


def index(ctx):
    base_url = ctx.public_base_url()
    public_fetish_count = len([f for f in ctx.engine.fetishes if f['id'] < ctx.player_fetish_base_id])
    return ctx.render_template(
        'index.html',
        display_version=ctx.display_version,
        app_version=ctx.app_version,
        amazon_associate_id=ctx.amazon_associate_id,
        adsense_client=ctx.adsense_client,
        adsense_slots=ctx.adsense_slots,
        base_url=base_url,
        public_fetish_count=public_fetish_count,
        learning_disabled=ctx.learning_disabled(),
    )


def result_og_image_url(base_url, name, probability, provisional=False):
    url = f'{base_url}/ogp.png?f={urllib.parse.quote(name or "")}&p={probability or ""}'
    return url + ('&provisional=1' if provisional else '')


def fetish_og_image_url(base_url, fetish_name, probability=90):
    return f'{base_url}/ogp.png?f={urllib.parse.quote(fetish_name or "")}&p={probability}'


def ogp_cache_headers():
    return {'Cache-Control': 'public, max-age=3600'}


def affiliate_search_url(ctx, query):
    query = str(query or '').strip()
    if not query or not ctx.amazon_associate_id:
        return ''
    url = f'https://www.amazon.co.jp/s?k={urllib.parse.quote(query)}'
    return url + f'&tag={urllib.parse.quote(ctx.amazon_associate_id)}'


def work_link(ctx, work):
    title = ctx.work_title(work)
    raw_url = work.get('url', '') if isinstance(work, dict) else ''
    url = ctx.safe_work_url(raw_url)
    if raw_url and not url:
        return {'title': title, 'url': '', 'fallback': False}
    if not url:
        url = affiliate_search_url(ctx, title)
    if url and ctx.amazon_associate_id and 'tag=' not in url:
        separator = '&' if '?' in url else '?'
        url = url + f'{separator}tag={urllib.parse.quote(ctx.amazon_associate_id)}'
    return {
        'title': title,
        'url': url,
        'work_id': work.get('work_id', '') if isinstance(work, dict) else '',
        'edition_id': work.get('edition_id', '') if isinstance(work, dict) else '',
        'fallback': False,
    }


def fallback_work_link(ctx, fetish_name):
    return {
        'title': f'{fetish_name}の関連作品を探す',
        'url': affiliate_search_url(ctx, fetish_name),
        'work_id': '',
        'edition_id': '',
        'fallback': True,
    }


def work_links(ctx, works, fallback_name=None):
    links = [work_link(ctx, work) for work in (works or [])]
    links = [link for link in links if link.get('title')]
    if not links and fallback_name:
        links = [fallback_work_link(ctx, fallback_name)]
    return links


def recommended_works(engine, fetish):
    provider = getattr(engine, 'get_recommended_works', None)
    return provider(fetish['id']) if callable(provider) else []


def fetish_index(ctx):
    base_url = ctx.public_base_url()
    fetish_log = ctx.engine.get_fetish_log()
    rows = []
    for fetish_index, fetish in enumerate(ctx.engine.fetishes):
        if fetish['id'] >= ctx.player_fetish_base_id:
            continue
        category, category_label = _dominant_fetish_category(ctx.engine, fetish_index)
        works = work_links(ctx, recommended_works(ctx.engine, fetish)[:3])
        log = fetish_log.get(fetish['id'], {'guessed': 0, 'correct': 0, 'wrong': 0})
        rows.append(
            {
                'id': fetish['id'],
                'name': fetish['name'],
                'desc': fetish['desc'],
                'works': works,
                'guessed': log.get('guessed', 0),
                'category': category,
                'category_label': category_label,
            }
        )
    rows.sort(key=lambda row: (-row['guessed'], row['id']))
    page_url = f'{base_url}/fetishes'
    json_ld = {
        '@context': 'https://schema.org',
        '@type': 'CollectionPage',
        'name': '性癖一覧 - へきネイター',
        'description': 'へきネイターで診断できる性癖の一覧。各性癖の意味、関連作品、診断ページへの入口をまとめています。',
        'url': page_url,
        'mainEntity': {
            '@type': 'ItemList',
            'numberOfItems': len(rows),
            'itemListElement': [
                {'@type': 'ListItem', 'position': i + 1, 'url': f'{base_url}/fetish/{row["id"]}', 'name': row['name']}
                for i, row in enumerate(rows[:50])
            ],
        },
    }
    return ctx.render_template(
        'fetishes.html',
        fetishes=rows,
        display_version=ctx.display_version,
        app_version=ctx.app_version,
        base_url=base_url,
        page_url=page_url,
        json_ld=json_ld,
        category_labels=FETISH_CATEGORY_LABELS,
    )


def fetish_detail(ctx, fetish_id):
    idx = ctx.engine.index_of(fetish_id)
    if idx is None:
        return (
            ctx.error_page.format(
                title='見つかりません', emoji='🔍', code='404', message='その性癖は存在しないか、削除されました。'
            ),
            404,
        )
    fetish = ctx.engine.fetishes[idx]

    related = []
    for related_id in ctx.fetish_relations.get(fetish_id, []):
        related_idx = ctx.engine.index_of(related_id)
        if related_idx is not None:
            related.append({'id': related_id, 'name': ctx.engine.fetishes[related_idx]['name']})

    works = work_links(ctx, recommended_works(ctx.engine, fetish))
    fallback_work = fallback_work_link(ctx, fetish['name']) if not works else None

    char_qs = []
    if idx < len(ctx.engine.matrix['yes']):
        row_yes = ctx.engine.matrix['yes'][idx]
        row_total = ctx.engine.matrix['total'][idx]
        scores = []
        for question_idx in range(len(ctx.engine.questions)):
            probability = row_yes[question_idx] / row_total[question_idx] if row_total[question_idx] > 0 else 0.5
            if abs(probability - 0.5) > 0.08:
                scores.append((probability, question_idx))
        scores.sort(reverse=True)
        for probability, question_idx in scores[:5]:
            char_qs.append({'text': ctx.engine.questions[question_idx]['text'], 'p': round(probability * 100)})

    fetish_log = ctx.engine.get_fetish_log()
    log = fetish_log.get(fetish_id, {'guessed': 0, 'correct': 0, 'wrong': 0})
    feedback_total = log.get('correct', 0) + log.get('wrong', 0)
    accuracy = round(log.get('correct', 0) / feedback_total * 100) if feedback_total else None
    base_url = ctx.public_base_url()
    work_names = [work['title'] for work in works[:6]]
    seo_desc = f'{fetish["name"]}とは、{fetish["desc"]} へきネイターでこの性癖に当てはまるか診断できます。'[:155]
    page_url = f'{base_url}/fetish/{fetish_id}'
    json_ld = {
        '@context': 'https://schema.org',
        '@type': 'Article',
        'headline': f'{fetish["name"]}とは？性癖診断とおすすめ作品',
        'description': seo_desc,
        'url': page_url,
        'isPartOf': {'@type': 'WebSite', 'name': 'へきネイター', 'url': base_url},
        'about': {'@type': 'Thing', 'name': fetish['name'], 'description': fetish['desc']},
    }
    if work_names:
        json_ld['mentions'] = [{'@type': 'CreativeWork', 'name': title} for title in work_names]
    return ctx.render_template(
        'fetish.html',
        fetish=fetish,
        works=works,
        fallback_work=fallback_work,
        work_names=work_names,
        related=related,
        char_qs=char_qs,
        log=log,
        acc=accuracy,
        display_version=ctx.display_version,
        og_image=fetish_og_image_url(base_url, fetish['name'], 90),
        base_url=base_url,
        page_url=page_url,
        seo_desc=seo_desc,
        json_ld=json_ld,
    )


def _render_result_share(ctx, *, name, probability, desc, share_url, image_url=None, provisional=False):
    base_url = ctx.public_base_url()
    body = ctx.render_template(
        'result_share.html',
        fetish_name=name,
        probability=probability,
        desc=desc,
        display_version=ctx.display_version,
        og_image=image_url or result_og_image_url(base_url, name, probability, provisional),
        share_url=share_url,
        share_text=ctx.result_share_text(name, probability, provisional=provisional, visitor=True),
        provisional=provisional,
        result_tagline=ctx.result_tagline(name, probability),
        result_title=ctx.result_title(probability),
        result_rarity=ctx.result_rarity(probability),
        adsense_client=ctx.adsense_client,
        adsense_slot=ctx.adsense_slots.get('share', ''),
    )
    return ctx.Response(body, headers={'X-Robots-Tag': 'noindex, follow'})


def _legacy_result_share_url(ctx, *, name, probability, desc, provisional=False):
    base_url = ctx.public_base_url()
    query = urllib.parse.urlencode(
        {
            'f': name,
            'p': probability,
            'd': desc,
        }
    )
    return f'{base_url}/r?{query}' + ('&provisional=1' if provisional else '')


def result_share(ctx):
    name = share.canonical_result_name(ctx.engine, ctx.request.args.get('f', '')[:180])
    if not name:
        return (
            ctx.error_page.format(title='見つかりません', emoji='🔍', code='404', message='診断結果が見つかりません。'),
            404,
        )
    probability = ctx.clean_probability(ctx.request.args.get('p', ''))
    desc = share.canonical_result_description(ctx.engine, name)[:120]
    ctx.record_share_event('result_page_view', result_name=name, channel='result_page', success=True)
    provisional = ctx.request.args.get('provisional') == '1'
    share_url = _legacy_result_share_url(ctx, name=name, probability=probability, desc=desc, provisional=provisional)
    return _render_result_share(
        ctx, name=name, probability=probability, desc=desc, share_url=share_url, provisional=provisional
    )


def result_share_by_id(ctx, share_id):
    rate_limit = getattr(ctx, 'rate_limit', None)
    if callable(rate_limit):
        limited = rate_limit('result_share_by_id', 120)
        if limited:
            return limited
    payload = share_links.resolve_link(share_id, environ=ctx.environ)
    if not payload:
        return (
            ctx.error_page.format(
                title='見つかりません', emoji='🔍', code='404', message='共有リンクが存在しないか、期限切れです。'
            ),
            404,
        )
    stored_name = payload.get('name', '')[:180]
    name = stored_name if payload.get('verified') is True else share.canonical_result_name(ctx.engine, stored_name)
    if not name:
        return (
            ctx.error_page.format(title='見つかりません', emoji='🔍', code='404', message='診断結果が見つかりません。'),
            404,
        )
    probability = ctx.clean_probability(payload.get('probability', ''))
    desc = (
        payload.get('desc', '')[:120]
        if payload.get('verified') is True
        else share.canonical_result_description(ctx.engine, name)[:120]
    )
    ctx.record_share_event('result_page_view', result_name=name, channel='result_page', success=True)
    return _render_result_share(
        ctx,
        name=name,
        probability=probability,
        desc=desc,
        share_url=f'{ctx.public_base_url()}/r/{share_id}',
        image_url=f'{ctx.public_base_url()}/r/{share_id}/ogp.png' if payload.get('verified') is True else None,
        provisional=payload.get('provisional') is True,
    )


def ogp_png_image(ctx):
    limited = ctx.rate_limit('ogp_png', 120)
    if limited:
        return limited
    requested_name = ctx.request.args.get('f', '???')[:180]
    name = (
        requested_name
        if requested_name in {'へきネイター', '???'}
        else share.canonical_result_name(ctx.engine, requested_name)
    )
    if not name:
        return {'status': 'error', 'message': '診断結果が見つかりません'}, 404
    return _render_png(
        ctx,
        name,
        ctx.clean_probability(ctx.request.args.get('p', '')),
        provisional=ctx.request.args.get('provisional') == '1',
    )


def snapshot_ogp_png(ctx, share_id):
    limited = ctx.rate_limit('ogp_png', 120)
    if limited:
        return limited
    payload = share_links.resolve_link(share_id, environ=ctx.environ)
    if not payload or payload.get('verified') is not True or not payload.get('name'):
        return {'status': 'error', 'message': '診断結果が見つかりません'}, 404
    return _render_png(
        ctx,
        payload['name'],
        ctx.clean_probability(payload.get('probability', '')),
        provisional=payload.get('provisional') is True,
    )


def _render_png(ctx, name, probability, provisional=False):
    body = (
        ctx.generate_ogp_png(name[:30], probability, provisional=True)
        if provisional
        else ctx.generate_ogp_png(name[:30], probability)
    )
    ctx.record_share_event('ogp_png_view', result_name=name[:30], channel='ogp', success=body is not None)
    if body is None:
        # Do not let crawlers cache a blank image for an hour after a transient render failure.
        return (
            {'status': 'error', 'message': '画像を生成できませんでした'},
            503,
            {'Cache-Control': 'no-store', 'Retry-After': '60'},
        )
    return ctx.Response(body, mimetype='image/png', headers=ogp_cache_headers())


def ogp_svg_image(ctx):
    requested_name = ctx.request.args.get('f', '???')[:180]
    name = (
        requested_name
        if requested_name in {'へきネイター', '???'}
        else share.canonical_result_name(ctx.engine, requested_name)
    )
    if not name:
        return {'status': 'error', 'message': '診断結果が見つかりません'}, 404
    name = name[:30]
    probability = ctx.clean_probability(ctx.request.args.get('p', ''))
    ctx.record_share_event('ogp_svg_view', result_name=name, channel='ogp', success=True)
    body = ctx.render_ogp_svg(name, probability)
    return ctx.Response(body, mimetype='image/svg+xml', headers=ogp_cache_headers())


def stats_page(ctx):
    fetish_log = ctx.engine.get_fetish_log()
    stats = ctx.engine.get_stats()
    rows = []
    for fetish in ctx.engine.fetishes:
        if fetish['id'] >= ctx.player_fetish_base_id:
            continue
        log = fetish_log.get(fetish['id'], {'guessed': 0, 'correct': 0, 'wrong': 0})
        guessed, correct, wrong = log['guessed'], log['correct'], log['wrong']
        feedback_total = correct + wrong
        accuracy = round(correct / feedback_total * 100) if feedback_total else None
        rows.append(
            {
                'id': fetish['id'],
                'name': fetish['name'],
                'guessed': guessed,
                'correct': correct,
                'wrong': wrong,
                'feedback_total': feedback_total,
                'unfeedback': max(0, guessed - feedback_total),
                'acc': accuracy,
            }
        )
    rows.sort(key=lambda row: -row['guessed'])
    top10 = [row for row in rows if row['guessed'] > 0][:10]
    total_guessed = sum(row['guessed'] for row in rows)
    total_correct = sum(row['correct'] for row in rows)
    total_feedback = sum(row['feedback_total'] for row in rows)
    ranked = [row for row in rows if row['feedback_total'] >= 3 and row['acc'] is not None]
    base_url = ctx.public_base_url()
    return ctx.render_template(
        'stats.html',
        top10=top10,
        play_count=stats['play_count'],
        learn_count=stats['learn_count'],
        total_guessed=total_guessed,
        total_feedback=total_feedback,
        overall_acc=round(total_correct / total_feedback * 100) if total_feedback else None,
        top_acc=sorted(ranked, key=lambda row: -row['acc'])[:5],
        total_fetishes=len([f for f in ctx.engine.fetishes if f['id'] < ctx.player_fetish_base_id]),
        display_version=ctx.display_version,
        base_url=base_url,
        page_url=f'{base_url}/stats',
    )


def privacy_page(ctx):
    return ctx.render_template(
        'privacy.html',
        display_version=ctx.display_version,
        app_version=ctx.app_version,
        base_url=ctx.public_base_url(),
    )


def robots_txt(ctx):
    host = ctx.public_base_url()
    body = f"""User-agent: *
Disallow: /admin
Disallow: /api/
Allow: /
Sitemap: {host}/sitemap.xml
"""
    return ctx.Response(body, mimetype='text/plain')


def sitemap_xml(ctx):
    host = ctx.public_base_url()
    urls = [host + '/', host + '/fetishes', host + '/stats', host + '/privacy']
    for fetish in ctx.engine.fetishes:
        if fetish['id'] < 10000:
            urls.append(f'{host}/fetish/{fetish["id"]}')
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in urls:
        priority = '1.0' if url == host + '/' else ('0.8' if url in (host + '/fetishes', host + '/stats') else '0.6')
        lines.append(f'  <url><loc>{_html.escape(url, quote=True)}</loc><priority>{priority}</priority></url>')
    lines.append('</urlset>')
    return ctx.Response('\n'.join(lines), mimetype='application/xml')


def create_blueprint(ctx_factory):
    bp = Blueprint('seo', __name__)

    @bp.route('/')
    def index_route():
        return index(ctx_factory())

    @bp.route('/fetishes')
    def fetish_index_route():
        return fetish_index(ctx_factory())

    @bp.route('/r')
    def result_share_route():
        return result_share(ctx_factory())

    @bp.route('/r/<share_id>')
    def result_share_by_id_route(share_id):
        return result_share_by_id(ctx_factory(), share_id)

    @bp.route('/r/<share_id>/ogp.png')
    def snapshot_ogp_png_route(share_id):
        return snapshot_ogp_png(ctx_factory(), share_id)

    @bp.route('/ogp.png')
    def ogp_png_image_route():
        return ogp_png_image(ctx_factory())

    @bp.route('/ogp')
    def ogp_svg_image_route():
        return ogp_svg_image(ctx_factory())

    @bp.route('/fetish/<int:fetish_id>')
    def fetish_detail_route(fetish_id):
        return fetish_detail(ctx_factory(), fetish_id)

    @bp.route('/stats')
    def stats_page_route():
        return stats_page(ctx_factory())

    @bp.route('/privacy')
    def privacy_page_route():
        return privacy_page(ctx_factory())

    @bp.route('/robots.txt')
    def robots_txt_route():
        return robots_txt(ctx_factory())

    @bp.route('/sitemap.xml')
    def sitemap_xml_route():
        return sitemap_xml(ctx_factory())

    return bp
