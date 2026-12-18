"""The team shop order screens, following the registration screens."""
from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods

from .audit import record_audit_event
from .models import Order
from .team import _allowed, _deny_or_login, _phone_tel, _phone_whatsapp, private_team_page


def _can_view(request):
    return _allowed(request, 'core.view_full_order')


def _can_change(request):
    return _allowed(request, 'core.change_order_status')


def _can_pay(request):
    return _allowed(request, 'core.record_order_payment')


def _can_fee(request):
    return _allowed(request, 'core.change_order_delivery_fee')


def _order_context(order):
    return {
        'order': order,
        'phone_tel': _phone_tel(order.phone or ''),
        'phone_whatsapp': _phone_whatsapp(order.phone or ''),
        'delivery_phone_tel': _phone_tel(order.delivery_phone or ''),
        'delivery_phone_whatsapp': _phone_whatsapp(order.delivery_phone or ''),
    }


@private_team_page
def order_list(request):
    if not _can_view(request):
        return _deny_or_login(request)
    orders = Order.objects.prefetch_related('items')
    status = request.GET.get('status', '')
    payment_status = request.GET.get('payment_status', '')
    method = request.GET.get('method', '')
    search = request.GET.get('q', '').strip()
    if status in {v for v, _ in Order.STATUS_CHOICES}:
        orders = orders.filter(status=status)
    else:
        status = ''
    if payment_status in {v for v, _ in Order.PAYMENT_STATUS_CHOICES}:
        orders = orders.filter(payment_status=payment_status)
    else:
        payment_status = ''
    if method in {v for v, _ in Order.PAYMENT_METHOD_CHOICES}:
        orders = orders.filter(payment_method=method)
    else:
        method = ''
    if search:
        q = (
            Q(name__icontains=search)
            | Q(phone__icontains=search)
            | Q(phone_normalised__icontains=search)
        )
        if search.isdigit():
            q |= Q(pk=int(search))
        # also allow MC-ORDER-12 style references
        digits = ''.join(ch for ch in search if ch.isdigit())
        if digits and digits != search:
            q |= Q(pk=int(digits))
        orders = orders.filter(q)
    items = list(orders)
    for order in items:
        order.items_summary_text = order.items_summary()
    return render(request, 'team/orders.html', {
        'page_title': 'Shop orders',
        'orders': items,
        'status': status,
        'payment_status': payment_status,
        'method': method,
        'search': search,
        'status_choices': Order.STATUS_CHOICES,
        'payment_status_choices': Order.PAYMENT_STATUS_CHOICES,
        'method_choices': Order.PAYMENT_METHOD_CHOICES,
        'counts': {
            'new': Order.objects.filter(status='new').count(),
            'unpaid': Order.objects.filter(payment_status='unpaid').count(),
            'paid': Order.objects.filter(payment_status='paid').count(),
        },
    })


@private_team_page
@require_http_methods(['GET', 'POST'])
def order_detail(request, pk):
    if not _can_view(request):
        return _deny_or_login(request)
    order = get_object_or_404(Order.objects.prefetch_related('items'), pk=pk)
    if request.method == 'POST':
        if not _can_change(request):
            return _deny_or_login(request)
        action = request.POST.get('action', '')
        if action == 'status':
            new_status = request.POST.get('status', '')
            if new_status in {v for v, _ in Order.STATUS_CHOICES} and new_status != order.status:
                order.status = new_status
                order.save(update_fields=['status'])
                record_audit_event(
                    'order_status_changed', user=request.user,
                    object_type='Order', object_id=order.pk,
                    detail='Order status changed to {}'.format(order.get_status_display()),
                )
                messages.success(request, 'Order status updated.')
        elif action == 'delivery_fee':
            if not _can_fee(request):
                return _deny_or_login(request)
            raw = request.POST.get('delivery_fee', '').strip()
            if raw == '':
                order.delivery_fee = None
            else:
                try:
                    fee = int(raw)
                except ValueError:
                    messages.error(request, 'Please enter a delivery fee in whole Uganda shillings.')
                    return redirect('team_order_detail', pk=order.pk)
                if fee < 0:
                    messages.error(request, 'Please enter a delivery fee of zero or more.')
                    return redirect('team_order_detail', pk=order.pk)
                order.delivery_fee = fee
            order.save(update_fields=['delivery_fee'])
            record_audit_event(
                'order_delivery_fee_set', user=request.user,
                object_type='Order', object_id=order.pk,
                detail='Delivery fee set',
            )
            messages.success(request, 'Delivery fee saved.')
        elif action == 'note':
            order.payment_note = request.POST.get('payment_note', '').strip()
            order.save(update_fields=['payment_note'])
            messages.success(request, 'Internal note saved.')
        return redirect('team_order_detail', pk=order.pk)
    record_audit_event(
        'order_opened', user=request.user,
        object_type='Order', object_id=order.pk,
        detail='Order details opened',
    )
    context = _order_context(order)
    context.update({
        'page_title': 'Shop order {}'.format(order.reference),
        'can_change': _can_change(request),
        'can_pay': _can_pay(request),
        'can_fee': _can_fee(request),
        'status_choices': Order.STATUS_CHOICES,
    })
    return render(request, 'team/order_detail.html', context)


class OrderPaidForm(forms.Form):
    note = forms.CharField(
        required=False, label='Payment note (optional)',
        widget=forms.Textarea(attrs={'rows': 3}),
    )


@private_team_page
@transaction.atomic
@require_POST
def order_action(request, pk, action):
    if action != 'paid':
        from django.http import Http404
        raise Http404
    if not _can_view(request):
        return _deny_or_login(request)
    if not _can_pay(request):
        return _deny_or_login(request)
    order = get_object_or_404(Order.objects.prefetch_related('items'), pk=pk)
    confirmed = request.POST.get('confirmed') == 'true'
    form = OrderPaidForm(request.POST if confirmed else None)
    if confirmed:
        if not form.is_valid():
            context = _order_context(order)
            context.update({
                'page_title': 'Mark order paid',
                'action_title': 'Mark order paid',
                'form': form,
            })
            return render(request, 'team/order_action_confirm.html', context, status=400)
        order.payment_status = 'paid'
        order.paid_at = timezone.now()
        order.paid_by = request.user.get_username()
        note = form.cleaned_data.get('note', '')
        if note:
            order.payment_note = note
        order.save(update_fields=[
            'payment_status', 'paid_at', 'paid_by', 'payment_note',
        ])
        record_audit_event(
            'order_paid', user=request.user,
            object_type='Order', object_id=order.pk,
            detail='Order marked paid',
        )
        messages.success(request, 'Order marked paid.')
        return redirect('team_order_detail', pk=order.pk)
    context = _order_context(order)
    context.update({
        'page_title': 'Mark order paid',
        'action_title': 'Mark order paid',
        'form': OrderPaidForm(),
    })
    return render(request, 'team/order_action_confirm.html', context)
