from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


PAGES = (
    '/shop/',
    '/for-schools/',
    '/',
    '/mindset-learn/',
    '/global-opportunities/',
    '/partners/',
)


class RevealStyleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden_reveal_elements = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get('class', '').split()
        if 'reveal' not in classes:
            return

        style = attrs.get('style', '').lower().replace(' ', '')
        if any(value in style for value in (
            'opacity:0',
            'visibility:hidden',
            'display:none',
        )):
            self.hidden_reveal_elements.append((tag, style))


class RevealFallbackTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.main_js = (Path(settings.BASE_DIR) / 'static' / 'js' / 'main.js').read_text()
        cls.style_css = (Path(settings.BASE_DIR) / 'static' / 'css' / 'style.css').read_text()

    def test_pages_load_reveal_script_and_reveals_are_not_hidden_inline(self):
        for url in PAGES:
            with self.subTest(url=url):
                response = self.client.get(url, follow=True)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                self.assertIn('/static/js/main.js', html)

                parser = RevealStyleParser()
                parser.feed(html)
                self.assertEqual(parser.hidden_reveal_elements, [])

    def test_reveal_script_includes_safety_fallbacks(self):
        self.assertIn("typeof window.IntersectionObserver === 'function'", self.main_js)
        self.assertIn("window.addEventListener('error', revealEverything)", self.main_js)
        self.assertIn("window.addEventListener('unhandledrejection', revealEverything)", self.main_js)
        self.assertIn("}, 1500)", self.main_js)
        self.assertIn("rootMargin: '0px 0px -40px 0px'", self.main_js)
        self.assertIn('threshold: 0', self.main_js)

    def test_reveals_are_visible_without_script_and_for_reduced_motion(self):
        self.assertIn('.reveal {\n    opacity: 1;\n    transform: none;\n}', self.style_css)
        self.assertIn('@media (prefers-reduced-motion: reduce) {\n    .reveal-active .reveal {', self.style_css)
