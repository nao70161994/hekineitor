import json
import os
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

from tests._app_test_support import APITestCase


def luminance(color):
    rgb = [int(color[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    return sum(w * v for w, v in zip((0.2126, 0.7152, 0.0722), linear))


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


class ResultShareAccessibilityTests(APITestCase):
    def test_snapshot_page_has_wrappable_heading_and_readable_text_and_actions(self):
        long_name = 'LongSyntheticResult' * 9
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'share_links.json'
            path.write_text(
                json.dumps({'Ab12Cd34': {'name': long_name, 'probability': '82', 'verified': True, 'desc': '確認用'}}),
                encoding='utf-8',
            )
            with patch.dict(os.environ, {'SHARE_LINKS_PATH': str(path)}):
                response = self.client.get('/r/Ab12Cd34')
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn(f'<h1 class="name">{long_name}</h1>', page)
        self.assertIn('.name, .desc, .share-box { overflow-wrap: anywhere; word-break: normal; }', page)
        self.assertIn('focus-visible', page)

        def declarations(selector):
            return re.search(r'(?m)^  ' + re.escape(selector) + r' \{([^}]+)\}', page).group(1)

        def fg(selector):
            return re.search(r'(?<!-)color: #([0-9a-f]{6});', declarations(selector)).group(1)

        def backgrounds(selector):
            declaration = re.search(r'(?<!-)background: ([^;]+);', declarations(selector)).group(1)
            return re.findall(r'#([0-9a-f]{6})', declaration)

        card_bg = backgrounds('.card')[0]
        for selector in ('.desc', '.sub', '.label', '.prob-note', '.name', '.prob'):
            self.assertGreaterEqual(contrast(fg(selector), card_bg), 4.5, selector)
        for selector in ('.share-link', '.btn'):
            for bg in backgrounds(selector):
                self.assertGreaterEqual(contrast(fg(selector), bg), 4.5, selector)
