import re
from html.parser import HTMLParser
from pathlib import Path

from django.test import SimpleTestCase, override_settings
from django.urls import reverse


ROOT = Path(__file__).resolve().parent.parent
CSS_PATH = ROOT / 'static' / 'css' / 'style.css'
HOME_REDESIGN_MARKER = '/* ===== Home redesign: visual refresh ===== */'


class HomeImageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.images.append(dict(attrs))


class HomeRedesignTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.response = cls.client_class().get('/')
        cls.html = cls.response.content.decode()

    def test_home_renders_the_slideshow_stats_tiles_and_stepper(self):
        self.assertContains(self.response, 'data-hero-slideshow')
        self.assertEqual(self.html.count('data-slide-index='), 4)

        self.assertContains(self.response, 'stats-row stats-row--home')
        self.assertContains(self.response, 'data-count="20000"')
        self.assertContains(self.response, 'data-count="1000"')
        self.assertContains(self.response, 'data-count="200"')
        self.assertContains(self.response, '>20,000+</span>')
        self.assertContains(self.response, '>1,000+</span>')
        self.assertContains(self.response, '>200+</span>')
        self.assertContains(self.response, '<span class="stat-number">2018</span>')

        self.assertEqual(self.html.count('class="eco-tile"'), 4)
        for title in ('M-Pass', 'Products and Kits', 'Schools', 'Global Opportunities'):
            with self.subTest(title=title):
                self.assertContains(self.response, f'<h3>{title}</h3>')

        self.assertEqual(self.html.count('role="tab"'), 3)
        self.assertEqual(self.html.count('role="tabpanel"'), 3)
        self.assertContains(self.response, 'role="tablist"')
        self.assertContains(
            self.response,
            'id="pathway-tab-discover" role="tab" aria-selected="true"',
        )
        self.assertContains(
            self.response,
            'id="pathway-panel-discover" role="tabpanel"',
        )

    def test_every_home_image_has_alt_width_and_height(self):
        parser = HomeImageParser()
        parser.feed(self.html)

        self.assertTrue(parser.images)
        for image in parser.images:
            source = image.get('src', 'unknown image')
            with self.subTest(src=source):
                self.assertTrue(image.get('alt', '').strip())
                self.assertRegex(image.get('width', ''), r'^\d+$')
                self.assertRegex(image.get('height', ''), r'^\d+$')

    def test_home_loads_home_script_and_main_script(self):
        self.assertContains(self.response, '/static/js/home.js')
        self.assertContains(self.response, '/static/js/main.js')

    def test_new_home_css_does_not_force_horizontal_overflow(self):
        stylesheet = CSS_PATH.read_text(encoding='utf-8')
        self.assertIn(HOME_REDESIGN_MARKER, stylesheet)
        new_css = stylesheet.split(HOME_REDESIGN_MARKER, 1)[1]

        declarations = re.findall(
            r'(?m)^\s*(?:min-)?width:\s*([0-9.]+)(px|vw)\s*;',
            new_css,
        )
        for value, unit in declarations:
            with self.subTest(value=value, unit=unit):
                limit = 1000 if unit == 'px' else 100
                self.assertLessEqual(float(value), limit)

    def test_home_keeps_existing_umami_events(self):
        for event in ('join-click', 'wro-uganda-link', 'go-mpass', 'go-shop'):
            with self.subTest(event=event):
                self.assertContains(self.response, f'data-umami-event="{event}"')

    def test_hero_keeps_badge_links_strip_and_phone_crop_data(self):
        self.assertContains(self.response, 'hero-corner-badge')
        self.assertContains(self.response, 'https://www.wrouganda.org/')
        self.assertContains(self.response, 'data-umami-event="wro-uganda-link"')
        self.assertContains(self.response, 'WRO affiliate')

        self.assertContains(self.response, f'href="{reverse("join")}"')
        self.assertContains(self.response, f'href="{reverse("for_schools")}"')
        self.assertContains(self.response, 'data-umami-event="join-click"')
        self.assertContains(self.response, 'data-umami-event-from="home"')

        self.assertEqual(self.html.count('--slide-position-mobile:'), 4)

    @override_settings(STEAM_EXPERIENCE_PUBLIC=True)
    def test_steam_strip_copy_and_link_are_unchanged(self):
        response = self.client_class().get('/')
        self.assertContains(
            response,
            'Registration is open for the STEAM Experience holiday program',
        )
        self.assertContains(response, 'data-umami-event="steam-strip-link"')
        self.assertContains(response, '>Learn more</a>')

    def test_phone_hero_rules_are_scoped_and_use_safe_area(self):
        stylesheet = CSS_PATH.read_text(encoding='utf-8')
        self.assertIn('@media (max-width: 640px)', stylesheet)
        self.assertIn('env(safe-area-inset-bottom, 0px)', stylesheet)
        self.assertIn('--slide-position-mobile', stylesheet)
