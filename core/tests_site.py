from pathlib import Path
import re

from django.test import SimpleTestCase, override_settings

from .sitemaps import StaticViewSitemap


SOCIAL_LINKS = {
    'Facebook': 'https://www.facebook.com/mindsetcoders/',
    'Instagram': 'https://www.instagram.com/mindsetcoders/',
    'X': 'https://x.com/mindsetcoder',
    'LinkedIn': 'https://ug.linkedin.com/company/mindsetcoders',
}


class SteamExperienceSiteTests(SimpleTestCase):
    @override_settings(STEAM_EXPERIENCE_PUBLIC=False)
    def test_dates_and_break_appear(self):
        response = self.client.get('/steam-experience/')

        self.assertContains(response, 'Discover: 23 to 27 November 2026')
        self.assertContains(response, 'Build: 30 November to 18 December 2026')
        self.assertContains(response, 'Christmas break: 21 December 2026 to 3 January 2027')
        self.assertContains(response, 'Innovate: 4 to 29 January 2027')
        self.assertContains(response, 'Classes resume on Monday, 4 January 2027.')
        self.assertContains(response, 'The programme follows the Discover, Build, Innovate pathway across eight teaching weeks.')

    @override_settings(STEAM_EXPERIENCE_PUBLIC=False)
    def test_payment_options_and_sibling_note_are_in_journey_and_faq(self):
        response = self.client.get('/steam-experience/')

        self.assertNotContains(response, 'data-umami-event="pay-click"')
        self.assertContains(
            response,
            'Choose how to pay when you register: Mobile Money or cash at the venue.',
        )
        self.assertContains(
            response,
            'Choose Mobile Money or cash at the venue. For Mobile Money, dial *244*9#. Merchant code: 125730 (Mindset Coders Uganda).',
        )
        self.assertContains(
            response,
            'Registering more than one child? Contact our team to arrange your 10% sibling discount before making payment.',
            count=2,
        )
        self.assertContains(response, 'Register your child first. You will see your fee and payment options on the next page.')
        self.assertContains(response, 'Read the refund and cancellation policy')

    @override_settings(STEAM_EXPERIENCE_PUBLIC=False)
    def test_registration_copy_is_always_shown(self):
        response = self.client.get('/steam-experience/')

        self.assertContains(response, 'Register your child first. You will see your fee and payment options on the next page.')


@override_settings(STEAM_EXPERIENCE_PUBLIC=False)
class RefundPolicySiteTests(SimpleTestCase):
    def test_page_renders_noindex_without_umami(self):
        response = self.client.get('/refund-policy/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<h1>Refund and cancellation policy</h1>')
        self.assertContains(response, '<meta name="robots" content="noindex, nofollow">')
        self.assertEqual(response['X-Robots-Tag'], 'noindex, nofollow')
        self.assertNotContains(response, 'cloud.umami.is/script.js')
        for policy in (
            'Registration is confirmed once payment has been received.',
            'Cancellations requested at least seven days before the registered stage begins may qualify for a refund, subject to any reasonable administrative deductions disclosed before payment.',
            'Cancellations requested less than seven days before a stage begins are generally non-refundable, except where an exception is approved.',
            'Once a stage has started, fees are generally non-refundable.',
            'If Mindset Coders cancels a programme, parents will be offered a full refund or the option to transfer their payment to another programme.',
            'Exceptional circumstances will be considered individually.',
        ):
            self.assertContains(response, policy)

    def test_page_is_not_in_the_sitemap(self):
        self.assertNotIn('refund_policy', StaticViewSitemap().items())


@override_settings(STEAM_EXPERIENCE_PUBLIC=True)
class PublicRefundPolicySiteTests(SimpleTestCase):
    def test_page_is_in_the_sitemap_when_steam_experience_is_public(self):
        self.assertIn('refund_policy', StaticViewSitemap().items())


class PrivacySiteTests(SimpleTestCase):
    def test_safeguarding_and_data_protection_copy_appears(self):
        response = self.client.get('/privacy/')

        self.assertContains(response, 'Child Safeguarding')
        self.assertContains(
            response,
            'Mindset Coders is committed to providing a safe, inclusive and respectful learning environment where every child can participate, explore, create and learn. We take child safeguarding seriously and work to protect children from abuse, exploitation, discrimination and harm throughout our programmes and activities.',
        )
        self.assertContains(response, 'Privacy and Data Protection')
        self.assertContains(
            response,
            "Mindset Coders respects the privacy of learners and their families. We collect personal information for legitimate programme, learning, communication and administrative purposes and take appropriate measures to protect it from unauthorised access, use or disclosure. Access is restricted to authorised personnel who need the information for their work. Children's photographs, videos and identifiable stories will only be used with appropriate consent. We do not sell children's personal information.",
        )


class HeaderAndSocialSiteTests(SimpleTestCase):
    def test_home_innovators_card_layout_tracks_rendered_card_count(self):
        response = self.client.get('/')
        stylesheet = (
            Path(__file__).resolve().parents[1] / 'static' / 'css' / 'style.css'
        ).read_text(encoding='utf-8')
        grid_rules = re.findall(
            r'(?m)^\.home-duo-grid\s*\{([^}]*)\}',
            stylesheet,
        )

        self.assertContains(response, 'Where young ideas meet opportunity')
        self.assertContains(response, 'class="home-duo-grid"')
        self.assertNotContains(response, 'Prepare for university, from here')
        self.assertFalse(
            any('repeat(2, 1fr)' in rule for rule in grid_rules),
        )
        self.assertTrue(
            any(
                'repeat(auto-fit, minmax(min(100%, 360px), 1fr))' in rule
                for rule in grid_rules
            ),
        )
        self.assertIn(
            '.home-duo-grid:not(:has(> .home-duo-card:nth-child(2))) > .home-duo-card',
            stylesheet,
        )

    def test_home_innovator_chips_link_to_their_contact_topics(self):
        response = self.client.get('/')

        for topic, label, icon in (
            ('fund', 'Fund', 'fa-hand-holding-dollar'),
            ('equip', 'Equip', 'fa-toolbox'),
            ('mentor', 'Mentor', 'fa-user-group'),
            ('circle-partner', 'Partner', 'fa-handshake'),
        ):
            with self.subTest(topic=topic):
                self.assertContains(
                    response,
                    '<a class="action-chip" href="/contact/?topic={}#contact-form">'.format(topic),
                    html=False,
                )
                self.assertContains(response, 'class="fa-solid {}"'.format(icon))
                self.assertContains(response, '</i> {}</a>'.format(label))

    def test_home_products_use_book_covers_and_shop_routes(self):
        response = self.client.get('/')
        html = response.content.decode()
        product_section = html.split(
            '<section class="home-section home-products reveal">', 1,
        )[1].split('</section>', 1)[0]
        bundle_index = product_section.index(
            '<a class="product-tile product-tile--bundle reveal"'
        )
        bundle_end = product_section.index('</a>', bundle_index)
        bundle_tile = product_section[bundle_index:bundle_end]

        self.assertIn('href="/shop/21st-century-skills-book-bundle/"', bundle_tile)
        self.assertIn('data-umami-event="contact-products"', bundle_tile)
        self.assertIn('data-umami-event-from="home"', bundle_tile)
        self.assertIn(
            'src="/static/images/book-bundle-three-books.jpg"',
            bundle_tile,
        )
        self.assertRegex(
            bundle_tile,
            r'<img[^>]+alt="[^"]+" width="766" height="381" loading="lazy"',
        )
        self.assertNotIn('UGX', bundle_tile)
        products = (
            ('science-experiments-for-kids', 'images/science-experiments-for-kids.jpg', '900', '600'),
            ('critical-thinking-for-kids', 'images/critical-thinking-for-kids.jpg', '900', '900'),
            ('ai-and-machine-learning-for-kids', 'images/ai-and-machine-learning-for-kids.jpg', '900', '900'),
            ('zuri-and-the-toy-that-wouldnt-move', 'images/zuri-and-the-toy-that-wouldnt-move.jpg', '900', '900'),
        )
        for slug, image, width, height in products:
            with self.subTest(slug=slug):
                self.assertIn('href="/shop/{}/"'.format(slug), product_section)
                self.assertIn(
                    'src="/static/{}"'.format(image),
                    product_section,
                )
                self.assertRegex(
                    product_section,
                    r'<img[^>]+src="/static/{}"[^>]+alt="[^"]+" '
                    r'width="{}" height="{}" loading="lazy"'.format(
                        re.escape(image), width, height,
                    ),
                )

        self.assertIn('href="/shop/"', product_section)
        self.assertRegex(
            product_section,
            r'<img[^>]+src="/static/images/robobox\.jpg"[^>]+alt="[^"]+" '
            r'width="900" height="600" loading="lazy"',
        )
        stylesheet = (
            Path(__file__).resolve().parents[1] / 'static' / 'css' / 'style.css'
        ).read_text(encoding='utf-8')
        self.assertIn(
            'grid-template-columns: repeat(3, minmax(0, 1fr));', stylesheet,
        )
        self.assertNotIn('grid-column: span 2;', stylesheet)
        self.assertIn('object-fit: contain;', stylesheet)
        self.assertNotIn('object-position: center top;', stylesheet)
        self.assertIn('@media (max-width: 500px)', stylesheet)
        self.assertNotIn('images/products/', product_section)
        self.assertNotIn("Byte's World", product_section)
        self.assertNotIn('Byte Thinks', product_section)
        self.assertNotIn('Mission cards', product_section)
        self.assertNotIn('Teacher resources', product_section)
        self.assertEqual(product_section.count('See all products'), 1)
        self.assertContains(
            response,
            'Tools, resources and systems that make STEAM education work.',
        )

    def test_header_has_no_login_and_keeps_m_pass(self):
        response = self.client.get('/')

        self.assertNotContains(response, '>Login</a>')
        self.assertContains(
            response,
            '<a href="https://mpass.mindsetlearn.org/" target="_blank" rel="noopener noreferrer" data-umami-event="go-mpass" data-umami-event-from="home">M-Pass</a>',
        )

    def test_social_links_render_in_footer_and_contact(self):
        home = self.client.get('/')
        contact = self.client.get('/contact/')

        for network, url in SOCIAL_LINKS.items():
            if network == 'LinkedIn':
                linkedin_link = (
                    'href="https://www.linkedin.com/company/mindsetcoders/" '
                    'target="_blank" rel="noopener noreferrer" '
                    'aria-label="Mindset Coders on LinkedIn" '
                    'data-umami-event="follow-linkedin"'
                )
                self.assertContains(home, linkedin_link, count=1)
                self.assertContains(contact, linkedin_link, count=2)
                continue
            link = (
                f'href="{url}" target="_blank" rel="noopener noreferrer" '
                f'aria-label="{network}" data-umami-event="social-click"'
            )
            network_name = network.lower()
            self.assertContains(home, link, count=1)
            self.assertContains(home, f'data-umami-event-network="{network_name}"')
            self.assertContains(contact, link, count=2)
