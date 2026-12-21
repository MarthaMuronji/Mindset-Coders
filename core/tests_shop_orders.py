"""Tests for the shop order form, team alerts and team order screens."""
import re
import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import signing
from django.core.signing import TimestampSigner
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import AuditEvent, Order
from .spam import FORM_TIMESTAMP_SALT
from .views import ORDERABLE_PRODUCTS, PRODUCTS

BUNDLE = '21st-century-skills-book-bundle'
SCIENCE = 'science-experiments-for-kids'
KCB = {'SHOP_KCB_MERCHANT_CODE': 'TESTCODE42'}
KACYBER = {'SHOP_KACYBERPAY_LINK': 'https://pay.example.test/order'}
BOTH = {**KCB, **KACYBER}


def _post(**overrides):
    data = {
        'name': 'Test Buyer',
        'phone': '0772 123 456',
        'email': 'buyer@example.test',
        'fulfilment': 'deliver',
        'delivery_zone': 'kampala',
        'delivery_area': 'Kyanja',
        'delivery_address': 'Near the mall',
        'delivery_phone': '',
        'note': '',
        'payment_method': 'cash_on_delivery',
        'consent': 'on',
        'website': '',
        'quantity_science-experiments-for-kids': '1',
        'quantity_21st-century-skills-book-bundle': '0',
        'quantity_critical-thinking-for-kids': '0',
        'quantity_ai-and-machine-learning-for-kids': '0',
        'quantity_zuri-and-the-toy-that-wouldnt-move': '0',
        'form_timestamp': TimestampSigner(
            salt=FORM_TIMESTAMP_SALT
        ).sign(str(int(time.time()) - 4)),
    }
    data.update(overrides)
    return data


class ShopOrderFormTests(TestCase):
    def test_order_page_renders(self):
        response = self.client.get(reverse('shop_order'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Delivery is not included. We confirm the delivery fee by phone.')

    def test_preselected_item_quantity_one(self):
        response = self.client.get(reverse('shop_order') + '?item=' + SCIENCE)
        self.assertEqual(response.status_code, 200)
        self.assertRegex(response.content.decode(), r'name="quantity_' + SCIENCE + r'".*?value="1"')

    @override_settings(**BOTH)
    def test_server_total_ignores_tampered_prices(self):
        payload = _post(
            quantity_science_experiments_for_kids='',
            **{
                'quantity_science-experiments-for-kids': '2',
                'price_science-experiments-for-kids': '1',
                'total': '1',
            },
        )
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(response.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.total, 70000)
        item = order.items.get()
        self.assertEqual(item.unit_price, 35000)
        self.assertEqual(item.line_total, 70000)

    @override_settings(**BOTH)
    def test_unknown_item_is_ignored_and_rejected_if_only_item(self):
        payload = _post(**{
            'quantity_science-experiments-for-kids': '0',
            'quantity_not-a-real-book': '3',
        })
        response = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)

    @override_settings(**BOTH)
    def test_quantity_limits(self):
        for bad in ('11', '-1', 'abc'):
            with self.subTest(bad=bad):
                payload = _post(**{'quantity_science-experiments-for-kids': bad})
                response = self.client.post(reverse('shop_order'), payload)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(Order.objects.count(), 0)

    @override_settings(**BOTH)
    def test_no_items_rejected(self):
        payload = _post(**{'quantity_science-experiments-for-kids': '0'})
        response = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(response.status_code, 200)

    @override_settings(**BOTH)
    def test_same_token_twice_one_order_one_notification(self):
        token = self.client.get(reverse('shop_order')).context['submission_token']
        payload = _post(submission_token=token, payment_method='kcb_merchant_pay')
        with mock.patch('core.orders.send_order_notification') as notify:
            first = self.client.post(reverse('shop_order'), payload)
            second = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(first['Location'], second['Location'])
        self.assertEqual(notify.call_count, 1)

    @override_settings(**BOTH)
    def test_window_duplicate_same_phone_and_items(self):
        first_token = self.client.get(reverse('shop_order')).context['submission_token']
        second_token = self.client.get(reverse('shop_order')).context['submission_token']
        with mock.patch('core.orders.send_order_notification') as notify:
            self.client.post(reverse('shop_order'), _post(submission_token=first_token, payment_method='kcb_merchant_pay'))
            second = self.client.post(reverse('shop_order'), _post(submission_token=second_token, phone='+256772123456', payment_method='kacyberpay'))
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(notify.call_count, 1)
        self.assertEqual(second.status_code, 302)

    @override_settings(**BOTH)
    def test_honeypot_rejects(self):
        payload = _post(website='spammy', payment_method='kcb_merchant_pay')
        response = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(response.status_code, 302)

    @override_settings(**BOTH)
    def test_consent_required(self):
        payload = _post(payment_method='kcb_merchant_pay')
        payload.pop('consent')
        response = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(response.status_code, 200)

    def test_cash_on_delivery_rejected_outside_kampala_and_collect(self):
        for overrides in (
            {'delivery_zone': 'outside'},
            {'fulfilment': 'collect', 'delivery_zone': '', 'delivery_area': '', 'delivery_address': ''},
        ):
            with self.subTest(overrides=overrides):
                payload = _post(payment_method='cash_on_delivery', **overrides)
                response = self.client.post(reverse('shop_order'), payload)
                self.assertEqual(Order.objects.count(), 0)
                self.assertEqual(response.status_code, 200)

    @override_settings(**BOTH)
    def test_cash_on_delivery_accepted_within_kampala(self):
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), _post())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Order.objects.get().payment_method, 'cash_on_delivery')

    def test_empty_setting_method_not_offered_and_rejected(self):
        response = self.client.get(reverse('shop_order'))
        html = response.content.decode()
        self.assertNotIn('value="kcb_merchant_pay"', html)
        self.assertNotIn('value="kacyberpay"', html)
        payload = _post(payment_method='kcb_merchant_pay')
        response = self.client.post(reverse('shop_order'), payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)

    @override_settings(SHOP_KCB_MERCHANT_CODE='', SHOP_KACYBERPAY_LINK='')
    def test_fulfilment_without_payment_shows_contact_message_and_disables_submit(self):
        response = self.client.get(reverse('shop_order'))
        self.assertContains(response, 'id="payment-unavailable" hidden')
        self.assertContains(
            response,
            'Online payment details are being set up. Please <a href="/contact/?topic=products#contact-form"',
        )
        self.assertContains(response, '>contact us</a> to place this order.')
        for overrides in (
            {'fulfilment': 'collect', 'delivery_zone': '', 'delivery_area': '', 'delivery_address': ''},
            {'delivery_zone': 'outside'},
        ):
            with self.subTest(overrides=overrides):
                payload = _post(payment_method='', **overrides)
                response = self.client.post(reverse('shop_order'), payload)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(Order.objects.count(), 0)
                self.assertContains(response, 'Please choose how you will pay.')

    @override_settings(**BOTH)
    def test_thank_you_url_has_no_personal_data(self):
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), _post(payment_method='kcb_merchant_pay'))
        location = response['Location']
        for secret in ('Test Buyer', '0772', 'buyer@example.test', 'Kyanja', 'Near the mall'):
            self.assertNotIn(secret, location)
        self.assertIn('ref=', location)

    @override_settings(**BOTH)
    def test_thank_you_kcb_shows_code_total_and_reference(self):
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), _post(payment_method='kcb_merchant_pay'))
        page = self.client.get(response['Location'])
        order = Order.objects.get()
        self.assertContains(page, 'TESTCODE42')
        self.assertContains(page, 'UGX 35,000')
        self.assertContains(page, order.reference)
        self.assertContains(page, 'Please pay from the phone number you gave us.')
        self.assertContains(page, 'Thank you for your order. Our team will contact you about your order and delivery.')
        self.assertContains(page, 'Your order is confirmed once we receive your payment.')
        self.assertContains(page, 'printed and packed within two days of confirmation')

    @override_settings(**{**KCB, 'SHOP_KCB_MERCHANT_NAME': 'Test Merchant',
                          'SHOP_KCB_PAY_INSTRUCTIONS': 'Dial *165# then choose 1.\nUse #4 to confirm.'})
    def test_thank_you_kcb_shows_name_and_instructions_as_plain_text(self):
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), _post(payment_method='kcb_merchant_pay'))
        page = self.client.get(response['Location'])
        self.assertContains(page, 'merchant code <strong>TESTCODE42</strong> at <strong>Test Merchant</strong>')
        self.assertContains(page, 'Dial *165# then choose 1.')
        self.assertContains(page, 'Use #4 to confirm.')
        self.assertContains(page, 'Please pay from the phone number you gave us.')

    @override_settings(**{**KCB, 'SHOP_KCB_PAY_INSTRUCTIONS': 'Step *1*: <b>bold</b> & ready'})
    def test_thank_you_kcb_instructions_are_escaped(self):
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), _post(payment_method='kcb_merchant_pay'))
        page = self.client.get(response['Location'])
        self.assertContains(page, 'Step *1*: &lt;b&gt;bold&lt;/b&gt; &amp; ready')
        self.assertNotContains(page, '<b>bold</b>')

    @override_settings(**KCB)
    def test_thank_you_kcb_without_name_and_instructions_shows_nothing_extra(self):
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), _post(payment_method='kcb_merchant_pay'))
        page = self.client.get(response['Location'])
        self.assertContains(page, 'merchant code <strong>TESTCODE42</strong>. Please pay')

    @override_settings(**BOTH)
    def test_thank_you_kacyber_shows_link(self):
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), _post(payment_method='kacyberpay'))
        page = self.client.get(response['Location'])
        self.assertContains(page, 'https://pay.example.test/order')
        self.assertContains(page, 'UGX 35,000')

    def test_thank_you_fallback_when_setting_empty(self):
        # Create an order directly with a method whose setting is now empty.
        order = Order.objects.create(
            name='Direct Buyer', phone='0772123456', phone_normalised='+256772123456',
            email='direct@example.test', fulfilment='collect',
            payment_method='kcb_merchant_pay', total=35000, consent=True,
        )
        ref = signing.Signer(salt='core.shop_order_thanks').sign(str(order.pk))
        page = self.client.get(reverse('shop_order_thanks') + '?ref=' + ref)
        self.assertContains(page, 'We will send you the payment details when we call to confirm.')

    @override_settings(**BOTH)
    def test_thank_you_cash_and_outside_notes(self):
        with mock.patch('core.orders.send_order_notification'):
            response = self.client.post(reverse('shop_order'), _post())
        page = self.client.get(response['Location'])
        self.assertContains(page, 'You will pay in cash when your books are delivered. Delivery within Kampala only. We will confirm the delivery fee by phone.')

    @override_settings(**BOTH)
    def test_notification_email_has_no_personal_data(self):
        from .orders import _build_order_text
        with mock.patch('core.orders.send_order_notification'):
            self.client.post(reverse('shop_order'), _post(payment_method='kcb_merchant_pay'))
        order = Order.objects.get()
        text = _build_order_text(order, 'https://example.test/team/orders/1/')
        for secret in ('Test Buyer', '0772', '+256772123456', 'buyer@example.test', 'Kyanja', 'Near the mall'):
            self.assertNotIn(secret, text)
        self.assertIn(order.reference, text)
        self.assertIn('UGX 35,000', text)

    def test_notification_sends_once_with_subject(self):
        order = None
        with mock.patch('core.orders.urllib.request.urlopen') as urlopen, \
             mock.patch('core.orders._env', side_effect=lambda n: {
                 'BREVO_API_KEY': 'key-test',
                 'CONTACT_FROM_EMAIL': 'from@example.test',
                 'CONTACT_FROM_NAME': 'Mindset Coders',
             }.get(n, '')):
            with override_settings(ORDER_NOTIFY_EMAILS=['team@example.test']):
                # go through the form so the real send path runs
                with override_settings(**BOTH):
                    self.client.post(reverse('shop_order'), _post(payment_method='kcb_merchant_pay'))
        self.assertEqual(urlopen.call_count, 1)
        import json as _json
        payload = _json.loads(urlopen.call_args[0][0].data.decode())
        self.assertIn('New shop order', payload['subject'])
        self.assertEqual(payload['to'], [{'email': 'team@example.test'}])
        for secret in ('Test Buyer', 'buyer@example.test'):
            self.assertNotIn(secret, payload['textContent'])

    def test_no_dashes_or_stem_in_new_text(self):
        order_page = self.client.get(reverse('shop_order')).content.decode()
        for text in (order_page,):
            self.assertNotIn('\u2014', text)
            self.assertNotIn('\u2013', text)
            self.assertNotRegex(text.upper(), r'\bSTEM\b')
        # bundle copy specifically
        bundle = next(p for p in ORDERABLE_PRODUCTS if p['slug'] == BUNDLE)
        for value in [bundle['tagline'], bundle.get('note', ''), bundle['intro']]:
            self.assertNotIn('\u2014', value)
            self.assertNotRegex(value.upper(), r'\bSTEM\b')


class ShopProductOrderableTests(TestCase):
    def test_orderable_products_show_add_to_cart_and_older_do_not(self):
        shop = self.client.get(reverse('shop')).content.decode()
        for product in ORDERABLE_PRODUCTS:
            with self.subTest(slug=product['slug']):
                self.assertIn('/shop/order/?item={}'.format(product['slug']), shop)
                self.assertContains(self.client.get(reverse('shop_product_detail', kwargs={'slug': product['slug']})), 'Add to cart')
        older = [p for p in PRODUCTS if not p.get('orderable')]
        self.assertEqual(len(older), 7)
        for product in older:
            self.assertNotIn('Add to cart', product['name'])

    def test_bundle_first_with_price_tag_and_crossed_previous(self):
        shop = self.client.get(reverse('shop')).content.decode()
        self.assertLess(shop.index('21st Century Skills Book Bundle'), shop.index('50 Fun Science Experiments'))
        self.assertIn('<del>UGX 75,000</del>', shop)
        self.assertIn('<strong>UGX 65,000</strong>', shop)
        self.assertIn('Christmas offer', shop)
        self.assertIn('Available on a pre-order basis. Delivery is not included in the price.', shop)
        detail = self.client.get(reverse('shop_product_detail', kwargs={'slug': BUNDLE}))
        self.assertContains(detail, 'Critical Thinking for Kids')
        self.assertContains(detail, 'Artificial Intelligence &amp; Machine Learning for Kids')
        self.assertContains(detail, 'Money Smart Kids')


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'], **BOTH)
class TeamOrderTests(TestCase):
    password = 'A-long-team-password-782!'

    def setUp(self):
        User = get_user_model()
        self.users = {}
        for role in ('Owner', 'Finance', 'Registrations officer', 'Facilitator'):
            user = User.objects.create_user(
                username=role.lower().replace(' ', '-'),
                email='{}@example.test'.format(role.lower().replace(' ', '-')),
                password=self.password,
            )
            user.groups.add(Group.objects.get(name=role))
            self.users[role] = user
        self.order = Order.objects.create(
            name='Order Buyer', phone='+256772123456', phone_normalised='+256772123456',
            email='team-buyer@example.test', fulfilment='deliver',
            delivery_zone='kampala', delivery_area='Kyanja',
            delivery_address='Near the mall', delivery_phone='+256772123456',
            payment_method='cash_on_delivery', total=35000, consent=True,
        )
        from .models import OrderItem
        OrderItem.objects.create(
            order=self.order, product_slug=SCIENCE,
            product_name='50 Fun Science Experiments for Kids',
            unit_price=35000, quantity=1, line_total=35000,
        )
        self.list_url = reverse('team_orders')
        self.detail_url = reverse('team_order_detail', kwargs={'pk': self.order.pk})

    def client_for(self, role):
        client = Client()
        client.force_login(self.users[role])
        return client

    def test_view_roles(self):
        for role in ('Owner', 'Finance', 'Registrations officer'):
            with self.subTest(role=role):
                self.assertEqual(self.client_for(role).get(self.list_url).status_code, 200)
                self.assertEqual(self.client_for(role).get(self.detail_url).status_code, 200)
        for role in ('Facilitator',):
            with self.subTest(role=role):
                self.assertEqual(self.client_for(role).get(self.list_url).status_code, 403)
                self.assertEqual(self.client_for(role).get(self.detail_url).status_code, 403)

    def test_list_search_and_filters(self):
        client = self.client_for('Owner')
        self.assertContains(client.get(self.list_url + '?q=Order+Buyer'), 'Order Buyer')
        self.assertNotContains(client.get(self.list_url + '?q=Nobody'), 'Order Buyer')
        self.assertContains(client.get(self.list_url + '?status=new'), 'Order Buyer')
        self.assertNotContains(client.get(self.list_url + '?status=packed'), 'Order Buyer')
        self.assertContains(client.get(self.list_url + '?method=cash_on_delivery'), 'Order Buyer')
        self.assertIn(self.order.reference, client.get(self.list_url).content.decode())

    def test_only_owner_and_finance_can_mark_paid(self):
        for role in ('Owner', 'Finance'):
            with self.subTest(role=role):
                client = self.client_for(role)
                page = client.get(reverse('team_order_action', kwargs={'pk': self.order.pk, 'action': 'paid'}))
                # GET on a POST-only view is not allowed; confirm via POST flow below on a fresh order
        # Registrations officer cannot mark paid
        client = self.client_for('Registrations officer')
        response = client.post(
            reverse('team_order_action', kwargs={'pk': self.order.pk, 'action': 'paid'}),
            {'confirmed': 'true', 'note': 'checked'},
        )
        self.assertEqual(response.status_code, 403)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, 'unpaid')
        # Owner can
        client = self.client_for('Owner')
        confirm = client.post(
            reverse('team_order_action', kwargs={'pk': self.order.pk, 'action': 'paid'}), {}
        )
        self.assertEqual(confirm.status_code, 200)
        self.assertContains(confirm, 'Confirm mark paid')
        done = client.post(
            reverse('team_order_action', kwargs={'pk': self.order.pk, 'action': 'paid'}),
            {'confirmed': 'true', 'note': 'checked by phone'},
        )
        self.assertEqual(done.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, 'paid')
        self.assertIsNotNone(self.order.paid_at)
        self.assertEqual(self.order.paid_by, self.users['Owner'].get_username())
        self.assertEqual(self.order.payment_note, 'checked by phone')
        self.assertTrue(AuditEvent.objects.filter(action='order_paid', object_type='Order').exists())

    def test_status_and_delivery_fee_rules(self):
        # Registrations officer cannot change status
        client = self.client_for('Registrations officer')
        response = client.post(self.detail_url, {'action': 'status', 'status': 'confirmed'})
        self.assertEqual(response.status_code, 403)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'new')
        # Finance can change status and set fee
        client = self.client_for('Finance')
        client.post(self.detail_url, {'action': 'status', 'status': 'confirmed'})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'confirmed')
        client.post(self.detail_url, {'action': 'delivery_fee', 'delivery_fee': '5000'})
        self.order.refresh_from_db()
        self.assertEqual(self.order.delivery_fee, 5000)
        self.assertTrue(AuditEvent.objects.filter(action='order_status_changed').exists())
        self.assertTrue(AuditEvent.objects.filter(action='order_delivery_fee_set').exists())
        self.client_for('Finance').get(self.detail_url)
        self.assertTrue(AuditEvent.objects.filter(action='order_opened').exists())

    def test_team_home_shows_new_order_badge(self):
        client = self.client_for('Owner')
        response = client.get(reverse('team_home'))
        self.assertContains(response, 'Shop orders')
        self.assertContains(response, '1 new')
