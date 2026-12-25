import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image, ImageChops

from scripts.ogp_validation import validate_ogp_image
from services import ogp


def ink_bounds(image, color):
    # Exact foreground colors isolate title, badge text, and label even though
    # their antialiased edges have neighboring shades.
    difference = ImageChops.difference(image, Image.new('RGB', image.size, color))
    r, g, b = difference.split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda x: 255 if x == 0 else 0).getbbox()


class OGPLayoutTests(unittest.TestCase):
    def test_long_title_and_score_pixels_do_not_overlap(self):
        cases = (
            ('眼鏡', '0'),
            ('眼鏡 × 白衣 × 静かな共同生活', '83'),
            ('静かな日々の何気ない仕草に見え隠れする優しさと知性の好み', '100'),
            ('SyntheticLongResultNameABCDEFGHIJKLM', '83'),
        )
        for name, score in cases:
            with self.subTest(name=name, score=score):
                body = ogp.generate_png(name, score)
                validate_ogp_image(body)
                image = Image.open(BytesIO(body)).convert('RGB')
                title = ink_bounds(image, (255, 248, 242))
                badge_text = ink_bounds(image, (245, 166, 35))
                badge_body = ink_bounds(image, (36, 20, 28))
                label = ink_bounds(image, (214, 224, 239))
                side = ink_bounds(image, (190, 202, 220))
                footer = ink_bounds(image, (92, 106, 128))
                self.assertGreaterEqual(title[0], 165)
                self.assertLessEqual(title[2], 1035)
                self.assertGreaterEqual(title[1] - label[3], 12)
                self.assertGreaterEqual(badge_body[1] - title[3], 18)
                self.assertGreater(badge_text[1], badge_body[1])
                self.assertLess(badge_text[3], badge_body[3])
                self.assertGreaterEqual(side[1] - badge_body[3], 20)
                self.assertGreaterEqual(footer[1] - side[3], 12)
                self.assertLessEqual(footer[3], 630)

    def test_wrapping_keeps_long_compound_within_three_lines(self):
        cases = ('眼鏡 × 白衣 × 静かな共同生活', '静かな日々の何気ない仕草に見え隠れする優しさと知性の好み')
        for name in cases:
            lines = ogp._split_ogp_name(name)
            self.assertLessEqual(len(lines), 3)
            self.assertEqual(''.join(lines).replace(' ', ''), name.replace(' ', ''))
        self.assertTrue(ogp._split_ogp_name('X' * 50)[-1].endswith('…'))

    def test_ascii_fallback_remains_renderable_and_zero_is_not_omitted(self):
        with patch('services.ogp._font_supports_text', return_value=False):
            body = ogp.generate_png('眼鏡', 0)
        validate_ogp_image(body)
        self.assertEqual(ogp._ogp_texts('眼鏡', 0, False)['prob'], 'Candidate score 0/100')
        self.assertEqual(ogp._ogp_texts('眼鏡', 0, False)['name'], 'Megane')
