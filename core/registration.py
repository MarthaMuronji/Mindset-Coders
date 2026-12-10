"""The Join page: one short registration form for parents and guardians.

The form, the two views and the team notification all live here, so the
Contact and Story pages keep working exactly as they did. Nothing on this
page takes a payment, and the page renders without a database.
"""
from datetime import timedelta
import json
import logging
import os
import secrets
import urllib.error
import urllib.request
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

try:
    from django.test.testcases import DatabaseOperationForbidden
except ImportError:
    DatabaseOperationForbidden = ()

from . import views
from .models import Registration
from .notifications import BREVO_SEND_URL, REGISTRATION_TIMEOUT_SECONDS
from .phone_numbers import PHONE_ERROR, normalize_phone_number
from .spam import create_form_timestamp, is_form_timestamp_valid

logger = logging.getLogger(__name__)

# The programme values the team shares as links. Only these preselect a
# programme when the page is opened with ?programme= in the address.
PRESELECTABLE_PROGRAMMES = ('holiday', 'weekend', 'school')

# The stage values the team shares as links, taken from the model itself,
# so they can never drift apart. Only these preselect a stage when the
# page is opened with ?stage= in the address.
PRESELECTABLE_STAGES = tuple(
    value for value, _label in Registration.STAGE_CHOICES
)

STAGE_DISPLAY_CHOICES = [
    ('discover', 'Discover (1 week)'),
    ('build', 'Build (3 weeks)'),
    ('innovate', 'Innovate (4 weeks)'),
    ('full', 'Full journey (paid upfront)'),
]

STAGE_FEES = {
    'discover': 150000,
    'build': 450000,
    'innovate': 600000,
    'full': 1200000,
}

# Shown on the Join page when saving fails, so the visitor can retry
SAVE_FAILED_MESSAGE = 'Sorry, we could not send your registration. Please try again in a moment.'
DUPLICATE_WINDOW = timedelta(minutes=15)


class RegistrationForm(forms.ModelForm):
    """The Join form.

    The honeypot field is declared but never listed in Meta.fields, so what
    a bot types into it can never reach the model, and there is no file
    field anywhere, so nothing can be uploaded.
    """

    # The model-derived checkbox would come out as required=False (Django
    # allows unchecked boxes), so consent is declared here to be a real
    # required checkbox
    consent = forms.BooleanField(
        required=True,
        label='I am the parent or guardian of this learner, and I agree to Mindset Coders contacting me about this registration.',
        error_messages={
            'required': 'Please tick this box so we can contact you about this registration.',
        },
    )

    parent_phone = forms.CharField(
        max_length=30,
        label='Your phone number',
        help_text=(
            'For example 0772 123 456 or +256 772 123 456.'
        ),
        error_messages={
            'required': PHONE_ERROR,
            'max_length': PHONE_ERROR,
        },
    )

    # A whole number between 3 and 25, with a friendly message instead of
    # Django's "Ensure this value is ...". The label lives here too, because
    # a declared field does not take its label from Meta.
    learner_age = forms.IntegerField(
        min_value=3,
        max_value=25,
        label="Learner's age",
        error_messages={
            'invalid': 'Please enter a whole number for the age, between 3 and 25.',
            'min_value': 'Please enter an age between 3 and 25.',
            'max_value': 'Please enter an age between 3 and 25.',
        },
    )

    # Spam trap, rendered hidden by the .honeypot-field wrapper in the template
    website = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'tabindex': '-1',
            'autocomplete': 'off',
            'aria-hidden': 'true',
        }),
    )

    # The stage belongs to the Holiday STEAM Experience only, so the
    # field itself is never required on its own. clean() below asks for
    # it when the programme is holiday, and clears it for every other
    # programme, which keeps one rule in one place.
    stage = forms.ChoiceField(
        choices=STAGE_DISPLAY_CHOICES,
        required=False,
        label='Stage',
        help_text='Every learner begins with Discover. Choose Build or Innovate only if your child has already completed Discover.',
    )

    payment_method = forms.ChoiceField(
        choices=(),
        required=False,
        label='How will you pay?',
        widget=forms.RadioSelect,
        error_messages={'required': 'Please choose how you will pay.'},
    )

    class Meta:
        model = Registration
        # consent and learner_age are declared above but stay in the field
        # list, so their answers still reach the model. The honeypot is left
        # out on purpose, and created_at and handled belong to the admin.
        fields = (
            'parent_name', 'parent_email', 'parent_phone', 'learner_name',
            'learner_age', 'school_name', 'programme', 'stage',
            'payment_method', 'consent',
        )
        labels = {
            'parent_name': 'Your name',
            'parent_email': 'Your email',
            'parent_phone': 'Your phone number',
            'learner_name': "Learner's name",
            'school_name': 'School (optional)',
            'programme': 'Programme',
        }

    def __init__(
        self,
        *args,
        **kwargs
    ):
        super().__init__(*args, **kwargs)
        programme = (
            self.data.get('programme')
            if self.is_bound
            else self.initial.get('programme')
        )
        self.show_payment_method = programme in ('', None, 'holiday')
        self.payment_method_required = programme == 'holiday'
        if self.show_payment_method:
            self.fields['payment_method'].choices = [
                ('online', 'Mobile Money (*244*9#)'),
                ('cash', 'Cash at the venue'),
            ]
            self.fields['payment_method'].required = (
                self.payment_method_required
            )
        else:
            self.fields.pop('payment_method')

    def clean_parent_email(self):
        email = self.cleaned_data['parent_email']
        domain = email.rsplit('@', 1)[-1].lower().rstrip('.')
        if domain == 'mindset-group.org' or domain.endswith('.mindset-group.org'):
            raise forms.ValidationError('Please check your email address.')
        return email

    def clean_parent_phone(self):
        try:
            return normalize_phone_number(self.cleaned_data['parent_phone'])
        except ValueError as error:
            raise forms.ValidationError(PHONE_ERROR) from error

    def clean(self):
        cleaned_data = super().clean()
        programme = cleaned_data.get('programme')
        if programme == 'holiday':
            if not cleaned_data.get('stage'):
                self.add_error(
                    'stage',
                    'Please choose a stage for the Holiday STEAM Experience.',
                )
        else:
            # The stage only describes the Holiday STEAM Experience, so
            # any other programme stores it empty
            cleaned_data['stage'] = ''
        return cleaned_data


def _build_registration_text(registration, admin_url):
    """Plain text for one saved registration, without personal details.

    The team can open the entry in the admin, so the email itself never
    needs a name, an age, a phone number or an address.
    """
    payment_method = (
        registration.get_payment_method_display() or 'Not selected'
    )
    amount_due = (
        'UGX {}'.format(registration.amount_due)
        if registration.amount_due is not None
        else 'Not set'
    )
    return (
        'A new registration was received. Programme: {}. Open it here: {}\n'
        'Payment method: {}\n'
        'Amount due: {}'
    ).format(
        registration.get_programme_display(),
        admin_url,
        payment_method,
        amount_due,
    )


def send_registration_notification(registration, admin_url):
    """Email the team about one saved registration. Never raises.

    The same Brevo helper pattern as the Contact form: without the three
    environment variables the feature is off, so local development needs no
    setup, and every problem is logged as a short warning.
    """
    api_key = os.environ.get('BREVO_API_KEY')
    notify_raw = os.environ.get('CONTACT_NOTIFY_EMAIL')
    from_email = os.environ.get('CONTACT_FROM_EMAIL')
    recipients = [a.strip() for a in notify_raw.split(',') if a.strip()] if notify_raw else []

    # Without these three the feature is off, so local development needs no setup
    if not api_key or not recipients or not from_email:
        return

    try:
        payload = {
            'sender': {
                'name': os.environ.get('CONTACT_FROM_NAME', 'Mindset Coders Website'),
                'email': from_email,
            },
            'to': [{'email': address} for address in recipients],
            # No reply-to on purpose: the email carries no personal
            # details, so a reply could never reach the parent
            'subject': 'New registration received',
            'textContent': _build_registration_text(registration, admin_url),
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
        response = urllib.request.urlopen(request, timeout=REGISTRATION_TIMEOUT_SECONDS)
        try:
            response.read()
        finally:
            response.close()
    except urllib.error.HTTPError as exc:
        # Log only the status, never the api key or the registration details
        logger.warning('Registration notification email failed with HTTP status %s', exc.code)
    except Exception as exc:
        logger.warning('Registration notification email failed (%s)', type(exc).__name__)


def _create_submission_token():
    return secrets.token_urlsafe(32)


def _normalize_learner_name(name):
    return ' '.join((name or '').split()).casefold()


def _find_by_submission_token(submission_token):
    if not submission_token:
        return None
    try:
        return Registration.objects.filter(
            submission_token=submission_token
        ).first()
    except DatabaseOperationForbidden:
        return None


def _find_recent_duplicate(registration):
    cutoff = timezone.now() - DUPLICATE_WINDOW
    try:
        candidates = list(
            Registration.objects
            .filter(
                parent_phone=registration.parent_phone,
                programme=registration.programme,
                stage=registration.stage,
                created_at__gte=cutoff,
            )
            .exclude(payment_status='cancelled')
            .exclude(parent_phone='Removed')
            .exclude(learner_name='Removed')
            .order_by('-created_at', '-pk')
        )
    except DatabaseOperationForbidden:
        return None
    target_learner = _normalize_learner_name(registration.learner_name)
    for candidate in candidates:
        if _normalize_learner_name(candidate.learner_name) == target_learner:
            return candidate
    return None


def _save_registration(registration):
    try:
        with transaction.atomic():
            registration.save()
    except DatabaseOperationForbidden:
        registration.save()


def _redirect_to_thanks(registration):
    # Only payment routing fields travel in the address, never
    # a name, age or contact detail.
    query = urlencode({
        'programme': registration.programme,
        'stage': registration.stage,
        'method': registration.payment_method,
    })
    return redirect('{}?{}'.format(reverse('join_thanks'), query))


def join(request):
    """The Join page: one short form, saved so the team can read it."""
    if request.method == 'POST':
        # Spam trap: humans never see this field, so pretend it worked
        # and store nothing at all
        if request.POST.get('website', '').strip():
            return redirect('join_thanks')
        form_timestamp = request.POST.get('form_timestamp', '')
        submitted_token = request.POST.get('submission_token', '').strip()[:64]
        submission_token = submitted_token or _create_submission_token()
        form = RegistrationForm(
            request.POST,
        )
        if not is_form_timestamp_valid(form_timestamp):
            form.add_error(
                None,
                'Please check your details and send it again.',
            )
            form_timestamp = create_form_timestamp()
        elif form.is_valid():
            registration = form.save(commit=False)
            if registration.programme == 'holiday':
                registration.amount_due = STAGE_FEES[registration.stage]
            else:
                registration.amount_due = None
            if not form.show_payment_method:
                registration.payment_method = ''
            registration.submission_token = submitted_token or None

            existing = _find_by_submission_token(submitted_token)
            if existing is not None:
                return _redirect_to_thanks(existing)
            existing = _find_recent_duplicate(registration)
            if existing is not None:
                return _redirect_to_thanks(existing)

            # Keep the registration so the team can track its payment.
            try:
                _save_registration(registration)
            except IntegrityError:
                existing = _find_by_submission_token(submitted_token)
                if existing is not None:
                    return _redirect_to_thanks(existing)
                messages.error(request, SAVE_FAILED_MESSAGE)
            except Exception:
                # Saving failed, so keep the typed input and ask to retry
                messages.error(request, SAVE_FAILED_MESSAGE)
            else:
                # Notify the team, but never let the email change the outcome above
                try:
                    team_url = request.build_absolute_uri(
                        reverse(
                            'team_registration_detail',
                            kwargs={'pk': registration.pk},
                        )
                    )
                    send_registration_notification(registration, team_url)
                except Exception:
                    logger.exception('Failed to send registration notification')
                return _redirect_to_thanks(registration)
    else:
        form_timestamp = create_form_timestamp()
        submission_token = _create_submission_token()
        programme = request.GET.get('programme', '')
        stage = request.GET.get('stage', '')
        initial = {}
        if programme in PRESELECTABLE_PROGRAMMES:
            # Only ever preselect a programme the form actually offers
            initial['programme'] = programme
        if stage in PRESELECTABLE_STAGES:
            # Only ever preselect a stage the form actually offers
            initial['stage'] = stage
        form = RegistrationForm(
            initial=initial,
        )
    current_stage = views.get_current_stage()
    return render(
        request,
        'join.html',
        {
            'form': form,
            'form_timestamp': form_timestamp,
            'submission_token': submission_token,
            'current_stage': current_stage,
            'current_stage_line': current_stage['line'],
        },
    )


def join_thanks(request):
    """The page shown after a registration has been stored.

    Holiday STEAM Experience registrations show their fee and payment
    instructions for a valid stage. Every other registration lands on the
    plain thank you page.
    """
    programme = request.GET.get('programme', '')
    stage = request.GET.get('stage', '')
    payment_method = request.GET.get('method', 'online')
    stage_labels = dict(STAGE_DISPLAY_CHOICES)
    stage_label = stage_labels.get(stage, '')
    fee = STAGE_FEES.get(stage)
    holiday_confirmation = (
        programme == 'holiday' and bool(stage_label) and fee is not None
    )
    cash_confirmation = holiday_confirmation and payment_method == 'cash'
    return render(request, 'join_thanks.html', {
        # The button to the STEAM Experience page only appears once that
        # page is public, the same rule the rest of the site follows
        'steam_public': settings.STEAM_EXPERIENCE_PUBLIC,
        'programme': programme,
        'stage_label': stage_label,
        'fee_text': 'UGX {:,}'.format(fee) if fee is not None else '',
        'holiday_confirmation': holiday_confirmation,
        'cash_confirmation': cash_confirmation,
        'cash_instructions': views.STEAM_EXPERIENCE.get(
            'cash_instructions', ''
        ),
        'cash_hold_note': views.STEAM_EXPERIENCE.get('cash_hold_note', ''),
        'discount_note': views.STEAM_EXPERIENCE.get('discount_note', ''),
    })
