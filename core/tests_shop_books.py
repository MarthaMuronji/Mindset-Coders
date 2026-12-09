import re
from html import unescape
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse
from django.utils.html import escape

from .views import SHOP_BOOKS


def book_tile_html(shop_html, slug):
    return next(
        card for card in shop_html.split('<div class="build-card')
        if '/shop/{}/'.format(slug) in card
    )


class ShopBooksTests(SimpleTestCase):
    def test_shop_and_book_detail_pages_render_without_database_access(self):
        self.assertEqual(self.client.get(reverse('shop')).status_code, 200)
        for book in SHOP_BOOKS:
            with self.subTest(slug=book['slug']):
                response = self.client.get(
                    reverse('shop_product_detail', kwargs={'slug': book['slug']})
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, escape(book['name']))

    def test_book_prices_are_integers_and_only_current_prices_are_shown(self):
        shop = self.client.get(reverse('shop'))
        for book in SHOP_BOOKS:
            with self.subTest(slug=book['slug']):
                self.assertIsInstance(book['price'], int)
                self.assertIsInstance(book['previous_price'], int)
                response = self.client.get(
                    reverse('shop_product_detail', kwargs={'slug': book['slug']})
                )
                self.assertContains(response, 'UGX {:,}'.format(book['price']))
                self.assertEqual(
                    book.get('show_previous_price', False),
                    book['slug'] == 'science-experiments-for-kids',
                )
                if not book.get('show_previous_price'):
                    self.assertNotContains(response, 'UGX {:,}'.format(book['previous_price']))
                self.assertNotContains(response, 'discount', status_code=200)
                self.assertContains(shop, 'UGX {:,}'.format(book['price']))
        self.assertNotContains(shop, 'discount', status_code=200)

    def test_christmas_offer_appears_only_for_the_science_book(self):
        shop = self.client.get(reverse('shop')).content.decode()
        pages = {
            book['slug']: self.client.get(
                reverse('shop_product_detail', kwargs={'slug': book['slug']})
            ).content.decode()
            for book in SHOP_BOOKS
        }
        self.assertEqual(shop.count('Christmas offer'), 1)
        self.assertEqual(pages['science-experiments-for-kids'].count('Christmas offer'), 1)
        for slug, page in pages.items():
            if slug != 'science-experiments-for-kids':
                self.assertNotIn('Christmas offer', page)

    def test_book_page_copy_has_no_dash_characters_or_stem(self):
        pages = [self.client.get(reverse('shop')).content.decode()]
        pages.extend(
            self.client.get(
                reverse('shop_product_detail', kwargs={'slug': book['slug']})
            ).content.decode()
            for book in SHOP_BOOKS
        )
        for page in pages:
            self.assertNotIn('\u2014', page)
            self.assertNotIn('\u2013', page)
            self.assertNotRegex(page.upper(), r'\bSTEM\b')

    def test_shop_book_pages_do_not_add_ordering_or_stock_copy(self):
        shop_html = self.client.get(reverse('shop')).content.decode()
        pages = [
            book_tile_html(shop_html, book['slug'])
            for book in SHOP_BOOKS
        ]
        pages.extend(
            self.client.get(
                reverse('shop_product_detail', kwargs={'slug': book['slug']})
            ).content.decode()
            for book in SHOP_BOOKS
        )
        for page in pages:
            plain_text = unescape(re.sub(r'<[^>]*>', ' ', page)).lower()
            for term in ('stock', 'delivery', 'ordering', 'payment'):
                self.assertNotIn(term, plain_text)

    def test_science_book_shows_previous_and_current_price_with_accessible_text(self):
        previous = 'UGX 45,000'
        current = 'UGX 35,000'
        accessible_text = 'Was UGX 45,000, now UGX 35,000'
        shop_html = self.client.get(reverse('shop')).content.decode()
        science_tile = book_tile_html(shop_html, 'science-experiments-for-kids')
        science_page = self.client.get(
            reverse(
                'shop_product_detail',
                kwargs={'slug': 'science-experiments-for-kids'},
            )
        ).content.decode()
        for content in (science_tile, science_page):
            with self.subTest(content=content[:60]):
                self.assertIn('<del>{}</del>'.format(previous), content)
                self.assertIn('<strong>{}</strong>'.format(current), content)
                self.assertIn(accessible_text, content)

    def test_other_books_do_not_show_a_previous_price(self):
        shop_html = self.client.get(reverse('shop')).content.decode()
        for book in SHOP_BOOKS:
            if book['slug'] == 'science-experiments-for-kids':
                continue
            tile = book_tile_html(shop_html, book['slug'])
            page = self.client.get(
                reverse('shop_product_detail', kwargs={'slug': book['slug']})
            ).content.decode()
            previous = 'UGX {:,}'.format(book['previous_price'])
            with self.subTest(slug=book['slug']):
                self.assertNotIn(previous, tile)
                self.assertNotIn(previous, page)

    def test_books_appear_before_existing_products_in_requested_order(self):
        response = self.client.get(reverse('shop'))
        html = response.content.decode()
        expected_names = [book['name'] for book in SHOP_BOOKS] + [
            "Byte's World / Coding Unplugged",
            'Byte Thinks / AI Unplugged',
            'RoboBOX',
            'Robotics kits',
            'STEAM learning kits',
            'Teacher resources',
            'Mission cards and other learning resources',
        ]
        cards = html.split('<div class="build-card')[1:]
        positions = [
            next(index for index, card in enumerate(cards) if escape(name) in card)
            for name in expected_names
        ]
        self.assertEqual(positions, sorted(positions))

    def test_shop_meta_descriptions_end_with_the_enquiry_sentence(self):
        response = self.client.get(reverse('shop'))
        html = response.content.decode()
        description = re.search(r'<meta name="description" content="([^"]*)">', html)
        og_description = re.search(r'<meta property="og:description" content="([^"]*)">', html)
        self.assertIsNotNone(description)
        self.assertIsNotNone(og_description)
        self.assertTrue(description.group(1).endswith('Send an enquiry to order.'))
        self.assertTrue(og_description.group(1).endswith('Send an enquiry to order.'))

    def test_shop_keeps_the_existing_online_ordering_sentence(self):
        self.assertContains(
            self.client.get(reverse('shop')),
            'Online ordering is not open yet. For now, send us a message and we will help you.',
        )

    def test_toy_storybook_does_not_show_an_age(self):
        response = self.client.get(
            reverse(
                'shop_product_detail',
                kwargs={'slug': 'zuri-and-the-toy-that-wouldnt-move'},
            )
        )
        self.assertNotContains(response, 'Ages:')

    def test_book_tiles_and_details_show_slug_jpegs_with_natural_dimensions(self):
        shop = self.client.get(reverse('shop'))
        for book in SHOP_BOOKS:
            image_path = Path('static/images/{}.jpg'.format(book['slug']))
            with self.subTest(slug=book['slug']):
                self.assertTrue(image_path.is_file())
                image_markup = (
                    'src="/static/images/{}.jpg" '
                    'alt="Cover of {} and an open page" '
                    'width="{}" height="{}"'
                ).format(
                    book['slug'], escape(book['name']),
                    book['image_width'], book['image_height'],
                )
                self.assertContains(shop, image_markup)
                detail = self.client.get(
                    reverse('shop_product_detail', kwargs={'slug': book['slug']})
                )
                self.assertContains(detail, image_markup)

    @mock.patch('core.views.finders.find', return_value=None)
    def test_missing_book_image_uses_the_existing_placeholder(self, _find):
        shop = self.client.get(reverse('shop'))
        self.assertContains(shop, 'Photo coming soon')
        detail = self.client.get(
            reverse(
                'shop_product_detail',
                kwargs={'slug': 'science-experiments-for-kids'},
            )
        )
        self.assertContains(detail, 'Photo coming soon')
        self.assertNotContains(detail, 'science-experiments-for-kids.jpg')

    def test_all_four_book_pages_appear_in_the_sitemap(self):
        response = self.client.get(reverse('django-sitemaps'))
        self.assertEqual(response.status_code, 200)
        for book in SHOP_BOOKS:
            with self.subTest(slug=book['slug']):
                self.assertContains(response, '/shop/{}/'.format(book['slug']))

    def test_book_enquiry_buttons_use_the_shop_product_event(self):
        shop = self.client.get(reverse('shop'))
        for book in SHOP_BOOKS:
            encoded_name = escape(book['name'])
            event_attributes = (
                'data-umami-event="contact-products" '
                'data-umami-event-from="shop" '
                'data-umami-event-product="{}"'.format(encoded_name)
            )
            with self.subTest(slug=book['slug']):
                self.assertContains(shop, event_attributes)
                detail = self.client.get(
                    reverse('shop_product_detail', kwargs={'slug': book['slug']})
                )
                self.assertContains(detail, event_attributes)

