def clean_probability(raw):
    try:
        value = max(0, min(float(str(raw)[:8]), 100))
    except (TypeError, ValueError):
        return ''
    return f'{value:.1f}'.rstrip('0').rstrip('.')


def _probability_value(prob):
    try:
        return float(prob)
    except (TypeError, ValueError):
        return 0


def result_title(prob):
    return '魔人の推理結果'


def result_rarity(prob):
    return 'AI観測ログ'


def result_share_text(name, prob, provisional=False, visitor=False):
    opening = '魔人の推理結果' if visitor else '私の推理結果'
    if provisional:
        opening += '（暫定）'
    lines = [f'{opening}：『{name or "???"}』']
    if prob is not None and str(prob) != '':
        lines.extend([f'候補スコア {prob} / 100（正解の確率ではありません。）'])
    lines.extend(['あなたなら、何を見抜かれる？'])
    return '\n'.join(lines)


def canonical_result_name(engine, raw_name):
    """Accept only a single known result name or a known compound result."""
    available = {str(item.get('name') or '').strip() for item in getattr(engine, 'fetishes', [])}
    parts = [part.strip() for part in str(raw_name or '').split(' × ')]
    if not parts or len(parts) > 3 or any(not part or part not in available for part in parts):
        return None
    return ' × '.join(parts)


def canonical_result_description(engine, name):
    available = {
        str(item.get('name') or '').strip(): str(item.get('desc') or '').strip()
        for item in getattr(engine, 'fetishes', [])
    }
    parts = [part.strip() for part in str(name or '').split(' × ')]
    return '\n'.join(available[part] for part in parts if part in available and available[part])


def result_tagline(name, prob):
    if not name:
        return ''
    return f'候補スコア {prob}/100' if prob else '観測済み'


def public_base_url(environ, request):
    """Return the public origin for SEO/share URLs.

    Set SITE_BASE_URL in production. Without it, production uses the known
    Render origin instead of trusting the request Host header.
    """
    environ = environ or {}
    configured = str(environ.get('SITE_BASE_URL') or '').strip().rstrip('/')
    if configured:
        return configured
    app_env = str(environ.get('APP_ENV') or '').strip().lower()
    if app_env in ('production', 'prod') or environ.get('RENDER'):
        render_url = str(environ.get('RENDER_EXTERNAL_URL') or '').strip().rstrip('/')
        return render_url or 'https://hekineitor.onrender.com'
    return str(getattr(request, 'host_url', '') or '').rstrip('/')
