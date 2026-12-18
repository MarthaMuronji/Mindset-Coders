"""Tests for the Shop cart: tiles, cart page, order summary and storage rules."""
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Order
from .tests_shop_orders import BOTH, SCIENCE, _post
from django.utils.html import escape

from .views import ORDERABLE_PRODUCTS, PRODUCTS

CART_JS = Path('static/js/cart.js')


class ShopCartTilesTests(TestCase):
    def test_tiles_show_add_to_cart_with_the_order_form_fallback(self):
        shop = self.client.get(reverse('shop')).content.decode()
        for product in ORDERABLE_PRODUCTS:
            with self.subTest(slug=product['slug']):
                self.assertIn('data-add-to-cart="{}"'.format(product['slug']), shop)
                self.assertIn('/shop/order/?item={}'.format(product['slug']), shop)
                self.assertContains(
                    self.client.get(
                        reverse('shop_product_detail', kwargs={'slug': product['slug']})
                    ),
                    'data-add-to-cart="{}"'.format(product['slug']),
                )
                self.assertIn('data-umami-event="add-to-cart"', shop)

    def test_tiles_do_not_offer_order_now(self):
        shop = self.client.get(reverse('shop')).content.decode()
        self.assertNotIn('Order now', shop)

    def test_older_tiles_keep_one_ask_button_and_no_cart_button(self):
        shop = self.client.get(reverse('shop')).content.decode()
        grid = shop.split('id="products"')[1]
        older = [product for product in PRODUCTS if not product.get('orderable')]
        self.assertEqual(len(older), 7)
        for product in older:
            with self.subTest(name=product['name']):
                card = next(
                    chunk for chunk in grid.split('<div class="build-card')
                    if escape(product['name']) in chunk
                )
                self.assertNotIn('Add to cart', card)
                self.assertEqual(card.count('>Ask about this</a>'), 1)


class ShopCartPageTests(TestCase):
    def test_cart_page_keeps_the_empty_state_hidden_for_the_script(self):
        response = self.client.get(reverse('shop_cart'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('id="cart-empty" class="cart-empty" hidden', html)
        self.assertIn('id="cart-lines" class="cart-lines" hidden', html)
        self.assertIn('<noscript>', html)
        self.assertContains(response, 'Your cart is empty.')
        self.assertContains(response, 'id="cart-data"')
        self.assertContains(response, 'Continue shopping')

    def test_cart_page_carries_server_prices_and_no_dashes(self):
        response = self.client.get(reverse('shop_cart'))
        html = response.content.decode()
        self.assertIn('data-price="65000"', html)
        self.assertIn('data-previous-price="75000"', html)
        self.assertNotIn('\u2014', html)
        self.assertNotIn('\u2013', html)
        self.assertNotRegex(html.upper(), r'\bSTEM\b')

    def test_cart_page_lists_the_orderable_products_only(self):
        html = self.client.get(reverse('shop_cart')).content.decode()
        data = html.split('id="cart-data"')[1]
        for product in ORDERABLE_PRODUCTS:
            self.assertIn('data-slug="{}"'.format(product['slug']), data)
        self.assertNotIn('RoboBOX', data)


class ShopCartScriptTests(TestCase):
    def test_cart_script_keeps_only_slug_and_quantity(self):
        js = CART_JS.read_text(encoding='utf-8')
        self.assertIn("var STORAGE_KEY = 'mindset_cart';", js)
        self.assertIn('clean.push({ slug: slug, quantity: quantity });', js)
        self.assertIn('JSON.stringify(memoryCart)', js)
        self.assertIn('try {', js)
        self.assertIn('catch (error)', js)

    def test_cart_script_holds_no_prices(self):
        js = CART_JS.read_text(encoding='utf-8')
        for product in ORDERABLE_PRODUCTS:
            for value in (product['price'], product['previous_price']):
                self.assertNotIn(str(value), js)
                self.assertNotIn('{:,}'.format(value), js)

    def test_cart_script_has_no_library(self):
        js = CART_JS.read_text(encoding='utf-8')
        for name in ('jquery', 'jQuery', 'import ', 'require('):
            self.assertNotIn(name, js)


@override_settings(**BOTH)
class ShopOrderCartSummaryTests(TestCase):
    def test_order_page_shows_the_previous_price_with_its_number(self):
        response = self.client.get(reverse('shop_order'))
        self.assertContains(response, '<del>UGX 75,000</del> UGX 65,000')

    def test_order_page_has_the_cart_summary_and_the_quantity_form(self):
        html = self.client.get(reverse('shop_order')).content.decode()
        self.assertIn('id="order-summary"', html)
        self.assertIn('id="cart-hidden-fields"', html)
        self.assertIn('<noscript>', html)
        self.assertIn(
            'name="quantity_{}"'.format(SCIENCE), html.split('<noscript>')[-1]
        )

    def test_order_page_ignores_tampered_prices_from_hidden_fields(self):
        payload = _post(
            payment_method='kcb_merchant_pay',
            **{
                'quantity_science-experiments-for-kids': '2',
                'price_science-experiments-for-kids': '1',
                'line_total_science-experiments-for-kids': '2',
                'total': '2',
            },
        )
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(response.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.total, 70000)
        self.assertEqual(order.items.get().line_total, 70000)

    def test_order_page_accepts_valid_slugs_and_quantities(self):
        payload = _post(
            payment_method='kcb_merchant_pay',
            **{
                'quantity_science-experiments-for-kids': '0',
                'quantity_21st-century-skills-book-bundle': '2',
                'quantity_critical-thinking-for-kids': '3',
            },
        )
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(response.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.total, 130000 + 75000)
        self.assertEqual(order.items.count(), 2)

    def test_order_page_still_applies_quantity_limits(self):
        for bad in ('0', '11', '-1'):
            with self.subTest(bad=bad):
                payload = _post(
                    payment_method='kcb_merchant_pay',
                    **{'quantity_science-experiments-for-kids': bad},
                )
                response = self.client.post(reverse('shop_order'), payload)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(Order.objects.count(), 0)


class ShopCartLifecycleTests(TestCase):
    def test_thank_you_page_clears_the_cart(self):
        order = Order.objects.create(
            name='Cart Buyer', phone='0772123456', phone_normalised='+256772123456',
            email='cart@example.test', fulfilment='collect',
            payment_method='cash_on_delivery', total=35000, consent=True,
        )
        from django.core import signing
        ref = signing.Signer(salt='core.shop_order_thanks').sign(str(order.pk))
        response = self.client.get(reverse('shop_order_thanks') + '?ref=' + ref)
        self.assertContains(response, "window.localStorage.removeItem('mindset_cart')")

    def test_no_new_migrations_and_order_model_unchanged(self):
        migrations = sorted(
            Path('core/migrations').glob('0*.py')
        )
        self.assertEqual(migrations[-1].name, '0019_order_models.py')
        self.assertEqual(Order._meta.db_table, 'core_order')
        for name in ('submission_token', 'payment_status', 'paid_at', 'paid_by', 'delivery_fee'):
            self.assertIsNotNone(Order._meta.get_field(name))
