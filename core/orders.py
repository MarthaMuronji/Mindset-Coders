"""The Shop order form: one form, saved so the team can confirm by phone.

Plain JavaScript only draws the payment choices and a running total. Every
price, every line and the total are worked out again here from the product
list, so nothing the browser sends about money is ever trusted.

No payment is taken on this site. The customer pays by KCB Merchant Pay, by
the Kacyber link, or in cash on delivery within Kampala, and the team checks
the payment before marking the order paid.
"""
from datetime import timedelta
import json
import logging
import secrets
import urllib.error
import urllib.request

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

try:
    from django.test.testcases import DatabaseOperationForbidden
except ImportError:
    DatabaseOperationForbidden = ()

from .models import Order, OrderItem
from .notifications import BREVO_SEND_URL, REGISTRATION_TIMEOUT_SECONDS
from .phone_numbers import PHONE_ERROR, normalize_phone_number
from .spam import create_form_timestamp, is_form_timestamp_valid
from . import views

logger = logging.getLogger(__name__)

SAVE_FAILED_MESSAGE = 'Sorry, we could not send your order. Please try again in a moment.'
DUPLICATE_WINDOW = timedelta(minutes=15)
THANKS_SALT = 'core.shop_order_thanks'

# The office wording comes from the registration flow, never invented here.
OFFICE_ADDRESS = views.STEAM_EXPERIENCE['venues'][0]

PAYMENT_METHOD_LABELS = {
    'kcb_merchant_pay': 'KCB Merchant Pay',
    'kacyberpay': 'Kacyber',
    'cash_on_delivery': 'Cash on delivery',
}


def _kcb_code():
    return getattr(settings, 'SHOP_KCB_MERCHANT_CODE', '') or ''


def _kacyber_link():
    return getattr(settings, 'SHOP_KACYBERPAY_LINK', '') or ''


def _validate_payment(values):
    """Raise ValueError if a chosen method is impossible for this order."""
    method = values['payment_method']
    fulfilment = values['fulfilment']
    zone = values.get('delivery_zone', '')
    if method == 'cash_on_delivery':
        if fulfilment != 'deliver' or zone != 'kampala':
            raise ValueError('Cash on delivery is available for delivery within Kampala only.')
    elif method == 'kcb_merchant_pay':
        if not _kcb_code():
            raise ValueError('KCB Merchant Pay is not available right now.')
    elif method == 'kacyberpay':
        if not _kacyber_link():
            raise ValueError('Kacyber is not available right now.')
    else:
        raise ValueError('Please choose how you will pay.')


def _offered_methods(fulfilment, zone):
    methods = []
    if _kcb_code():
        methods.append('kcb_merchant_pay')
    if _kacyber_link():
        methods.append('kacyberpay')
    if fulfilment == 'deliver' and zone == 'kampala':
        methods.append('cash_on_delivery')
    return methods


def _order_products():
    products = []
    for product in views.ORDERABLE_PRODUCTS:
        item = dict(product)
        item['display_price'] = '{:,}'.format(product['price'])
        products.append(item)
    return products


class ShopOrderForm(forms.Form):
    name = forms.CharField(max_length=100, label='Your name')
    phone = forms.CharField(max_length=30, label='Your phone number')
    email = forms.EmailField(label='Your email')
    fulfilment = forms.ChoiceField(
        choices=Order.FULFILMENT_CHOICES,
        label='How would you like to get your books?',
        widget=forms.RadioSelect,
    )
    delivery_zone = forms.ChoiceField(
        choices=Order.DELIVERY_ZONE_CHOICES,
        required=False,
        label='Where should we deliver?',
        widget=forms.RadioSelect,
    )
    delivery_area = forms.CharField(
        max_length=200, required=False, label='Area'
    )
    delivery_address = forms.CharField(
        max_length=300, required=False, label='Street or landmark'
    )
    delivery_phone = forms.CharField(
        max_length=30,
        required=False,
        label='Phone number the rider can call',
        help_text='Leave this blank to use the phone number above.',
    )
    note = forms.CharField(
        required=False,
        label='Anything we should know? (optional)',
        widget=forms.Textarea(attrs={'rows': 3}),
    )
    payment_method = forms.ChoiceField(
        choices=(),
        required=False,
        label='How will you pay?',
        widget=forms.RadioSelect,
        error_messages={'required': 'Please choose how you will pay.'},
    )
    consent = forms.BooleanField(
        required=True,
        label='I agree to Mindset Coders contacting me about this order.',
        error_messages={
            'required': 'Please tick this box so we can contact you about this order.',
        },
    )
    website = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'tabindex': '-1',
            'autocomplete': 'off',
            'aria-hidden': 'true',
        }),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = []
        for value in ('kcb_merchant_pay', 'kacyberpay', 'cash_on_delivery'):
            if value == 'cash_on_delivery':
                choices.append((value, PAYMENT_METHOD_LABELS[value]))
            elif value == 'kcb_merchant_pay' and _kcb_code():
                choices.append((value, PAYMENT_METHOD_LABELS[value]))
            elif value == 'kacyberpay' and _kacyber_link():
                choices.append((value, PAYMENT_METHOD_LABELS[value]))
        self.fields['payment_method'].choices = choices

    def clean_phone(self):
        try:
            return normalize_phone_number(self.cleaned_data['phone'])
        except ValueError as error:
            raise forms.ValidationError(PHONE_ERROR) from error

    def clean_delivery_phone(self):
        value = self.cleaned_data.get('delivery_phone', '')
        if not value:
            return ''
        try:
            return normalize_phone_number(value)
        except ValueError as error:
            raise forms.ValidationError(PHONE_ERROR) from error

    def clean(self):
        cleaned = super().clean()
        # Quantities always come from the orderable product list. Any other
        # key the browser sends (prices, totals, unknown slugs) is ignored,
        # and a quantity outside 1 to 10 for an ordered item is an error.
        items = []
        total = 0
        for product in views.ORDERABLE_PRODUCTS:
            raw = str(self.data.get('quantity_{}'.format(product['slug']), '')).strip()
            if raw == '':
                quantity = 0
            else:
                try:
                    quantity = int(raw)
                except (TypeError, ValueError):
                    self.add_error(
                        None,
                        'Please check the quantities and send your order again.',
                    )
                    return cleaned
            if quantity < 0 or quantity > 10:
                self.add_error(
                    None,
                    'Please choose a quantity between 1 and 10 for each book.',
                )
                return cleaned
            if quantity:
                line_total = product['price'] * quantity
                items.append({
                    'slug': product['slug'],
                    'name': product['name'],
                    'unit_price': product['price'],
                    'quantity': quantity,
                    'line_total': line_total,
                })
                total += line_total
        if not items:
            self.add_error(
                None, 'Please choose at least one book to order.'
            )
            return cleaned
        cleaned['items'] = items
        cleaned['total'] = total

        fulfilment = cleaned.get('fulfilment')
        if fulfilment == 'deliver':
            zone = cleaned.get('delivery_zone', '')
            if zone not in ('kampala', 'outside'):
                self.add_error(
                    'delivery_zone',
                    'Please tell us whether delivery is within Kampala or outside Kampala.',
                )
            if not cleaned.get('delivery_area'):
                self.add_error('delivery_area', 'Please tell us your area.')
            if not cleaned.get('delivery_address'):
                self.add_error(
                    'delivery_address', 'Please tell us a street or a landmark.'
                )
        if not cleaned.get('payment_method'):
            self.add_error('payment_method', 'Please choose how you will pay.')
        else:
            try:
                _validate_payment(cleaned)
            except ValueError as error:
                self.add_error('payment_method', str(error))
        return cleaned


def _find_by_submission_token(token):
    if not token:
        return None
    try:
        return Order.objects.filter(submission_token=token).first()
    except DatabaseOperationForbidden:
        return None


def _items_key(order):
    return tuple(sorted(
        (item.product_slug, item.quantity) for item in order.items.all()
    ))


def _find_recent_duplicate(order, items):
    cutoff = timezone.now() - DUPLICATE_WINDOW
    try:
        candidates = list(
            Order.objects.filter(
                phone_normalised=order.phone_normalised,
                created_at__gte=cutoff,
            ).exclude(status='cancelled').order_by('-created_at', '-pk')
        )
    except DatabaseOperationForbidden:
        return None
    target = tuple(sorted((i['slug'], i['quantity']) for i in items))
    for candidate in candidates:
        if _items_key(candidate) == target:
            return candidate
    return None


def _signed_reference(order):
    return signing.Signer(salt=THANKS_SALT).sign(str(order.pk))


def _redirect_to_thanks(order):
    query = 'ref={}'.format(signing.Signer(salt=THANKS_SALT).sign(str(order.pk)))
    return redirect('{}?{}'.format(reverse('shop_order_thanks'), query))


def _build_order_text(order, team_url):
    """Team alert body. It carries no personal details, on purpose."""
    item_count = sum(item.quantity for item in order.items.all())
    zone = ''
    if order.fulfilment == 'deliver':
        zone = (
            'Within Kampala' if order.delivery_zone == 'kampala'
            else 'Outside Kampala'
        )
    lines = [
        'A new shop order was received.',
        '',
        'Order number: {}'.format(order.reference),
        'Number of items: {}'.format(item_count),
        'Total: UGX {:,}'.format(order.total),
        'Payment method: {}'.format(order.get_payment_method_display()),
        'Fulfilment: {}'.format(order.get_fulfilment_display()),
    ]
    if zone:
        lines.append('Delivery: {}'.format(zone))
    lines.extend(['', 'Open it here: {}'.format(team_url)])
    return '\n'.join(lines)


def send_order_notification(order, team_url):
    """Email the team about one new order. Never raises."""
    recipients = list(getattr(settings, 'ORDER_NOTIFY_EMAILS', []) or [])
    api_key = _env('BREVO_API_KEY')
    from_email = _env('CONTACT_FROM_EMAIL')
    if not api_key or not recipients or not from_email:
        return
    try:
        payload = {
            'sender': {
                'name': _env('CONTACT_FROM_NAME') or 'Mindset Coders Website',
                'email': from_email,
            },
            'to': [{'email': address} for address in recipients],
            'subject': 'New shop order {}'.format(order.reference),
            'textContent': _build_order_text(order, team_url),
        }
        request = urllib.request.Request(
            BREVO_SEND_URL,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'api-key': api_key,
                'content-type': 'application/json',
                'accept': 'application/json',
            },
            method='POST',
        )
        response = urllib.request.urlopen(
            request, timeout=REGISTRATION_TIMEOUT_SECONDS
        )
        try:
            response.read()
        finally:
            response.close()
    except urllib.error.HTTPError as exc:
        logger.warning(
            'Order notification email failed with HTTP status %s', exc.code
        )
    except Exception as exc:
        logger.warning(
            'Order notification email failed (%s)', type(exc).__name__
        )


def _env(name):
    import os
    return os.environ.get(name, '').strip()


def _save_order(order, items):
    with transaction.atomic():
        order.save()
        OrderItem.objects.bulk_create([
            OrderItem(
                order=order,
                product_slug=item['slug'],
                product_name=item['name'],
                unit_price=item['unit_price'],
                quantity=item['quantity'],
                line_total=item['line_total'],
            )
            for item in items
        ])
    return order


def shop_order(request):
    if request.method == 'POST':
        if request.POST.get('website', '').strip():
            return redirect('shop_order_thanks')
        form_timestamp = request.POST.get('form_timestamp', '')
        submitted_token = request.POST.get('submission_token', '').strip()[:64]
        submission_token = submitted_token or secrets.token_urlsafe(32)
        form = ShopOrderForm(request.POST)
        if not is_form_timestamp_valid(form_timestamp):
            form.add_error(None, 'Please check your details and send it again.')
            form_timestamp = create_form_timestamp()
        elif form.is_valid():
            data = form.cleaned_data
            phone = data['phone']
            delivery_phone = data.get('delivery_phone') or phone
            order = Order(
                name=data['name'],
                phone=phone,
                phone_normalised=phone,
                email=data['email'],
                fulfilment=data['fulfilment'],
                delivery_zone=data.get('delivery_zone', '') if data['fulfilment'] == 'deliver' else '',
                delivery_area=data.get('delivery_area', '') if data['fulfilment'] == 'deliver' else '',
                delivery_address=data.get('delivery_address', '') if data['fulfilment'] == 'deliver' else '',
                delivery_phone=delivery_phone if data['fulfilment'] == 'deliver' else '',
                note=data.get('note', ''),
                consent=True,
                payment_method=data['payment_method'],
                total=data['total'],
                submission_token=submitted_token or None,
            )
            existing = _find_by_submission_token(submitted_token)
            if existing is not None:
                return _redirect_to_thanks(existing)
            existing = _find_recent_duplicate(order, data['items'])
            if existing is not None:
                return _redirect_to_thanks(existing)
            try:
                try:
                    with transaction.atomic():
                        _save_order(order, data['items'])
                except DatabaseOperationForbidden:
                    _save_order(order, data['items'])
            except IntegrityError:
                existing = _find_by_submission_token(submitted_token)
                if existing is not None:
                    return _redirect_to_thanks(existing)
                messages.error(request, SAVE_FAILED_MESSAGE)
            except Exception:
                messages.error(request, SAVE_FAILED_MESSAGE)
            else:
                try:
                    team_url = request.build_absolute_uri(reverse(
                        'team_order_detail', kwargs={'pk': order.pk}
                    ))
                    send_order_notification(order, team_url)
                except Exception:
                    logger.exception('Failed to send order notification')
                return _redirect_to_thanks(order)
    else:
        form_timestamp = create_form_timestamp()
        submission_token = secrets.token_urlsafe(32)
        form = ShopOrderForm()
    preselected = request.GET.get('item', '')
    if request.method == 'GET' and preselected in views.ORDERABLE_PRODUCTS_BY_SLUG:
        preselected_quantity = preselected
    bound_quantities = {}
    if request.method == 'POST':
        for product in views.ORDERABLE_PRODUCTS:
            bound_quantities[product['slug']] = request.POST.get(
                'quantity_{}'.format(product['slug']), '0'
            )
    order_products = _order_products()
    for product in order_products:
        if request.method == 'GET' and product['slug'] == preselected:
            product['quantity_value'] = '1'
        else:
            product['quantity_value'] = bound_quantities.get(product['slug'], '0')
    return render(request, 'shop_order.html', {
        'form': form,
        'form_timestamp': form_timestamp,
        'submission_token': submission_token,
        'products': order_products,
        'preselected': preselected if preselected in views.ORDERABLE_PRODUCTS_BY_SLUG else '',
        'bound_quantities': bound_quantities,
        'is_bound_post': request.method == 'POST',
        'kcb_available': bool(_kcb_code()),
        'kacyber_available': bool(_kacyber_link()),
    })


def shop_order_thanks(request):
    signed = request.GET.get('ref', '')
    order = None
    try:
        pk = signing.Signer(salt=THANKS_SALT).unsign(signed)
        order = get_object_or_404(Order, pk=pk)
    except signing.BadSignature:
        order = None
    method = order.payment_method if order else ''
    show_kcb = method == 'kcb_merchant_pay' and bool(_kcb_code())
    show_kacyber = method == 'kacyberpay' and bool(_kacyber_link())
    fallback = method in ('kcb_merchant_pay', 'kacyberpay') and not (show_kcb or show_kacyber)
    return render(request, 'shop_order_thanks.html', {
        'order': order,
        'reference': order.reference if order else '',
        'total_text': 'UGX {:,}'.format(order.total) if order else '',
        'show_kcb': show_kcb,
        'kcb_code': _kcb_code() if show_kcb else '',
        'show_kacyber': show_kacyber,
        'kacyber_link': _kacyber_link() if show_kacyber else '',
        'show_fallback': fallback,
        'show_outside_note': bool(order and order.fulfilment == 'deliver' and order.delivery_zone == 'outside'),
        'show_online_note': method in ('kcb_merchant_pay', 'kacyberpay'),
        'office_address': OFFICE_ADDRESS,
    })
