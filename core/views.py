import csv
import io
import logging
from datetime import date, datetime
from functools import wraps
from typing import ClassVar
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.staticfiles import finders
from django.contrib import messages
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.core.paginator import Paginator
from django.db import Error, transaction
from django.db.models import Count
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from PIL import Image, ImageOps, UnidentifiedImageError

from .audit import record_audit_event
from .forms import (
    BlogPostFilterForm,
    BlogPostForm,
    ContactForm,
    JobApplicationFilterForm,
    JobApplicationForm,
    JobApplicationStatusForm,
    ReviewStoryForm,
    StoryForm,
)
from .models import CareerRoleState, ContactMessage, JobApplication, Post, PostImage, Story
from .notifications import send_contact_notification
from .spam import (
    contact_rate_limit_exceeded,
    create_form_timestamp,
    is_form_timestamp_valid,
)
from .team import _deny_or_login, _require_permission, private_team_page
from .templatetags.post_content import clean_post_content

logger = logging.getLogger(__name__)

# Starting text for the message box when someone arrives from a route card.
# Any other topic value is ignored, and the value is never printed anywhere.
TOPIC_STARTERS = {
    'learner': 'I am interested in joining a Mindset Coders programme.',
    'school': 'I would like to bring STEAM to our school.',
    'global': 'I would like to know more about global opportunities.',
    'products': 'I would like to know more about your products and resources.',
    'partner': 'I would like to partner with Mindset Coders.',
    'story': 'I would like to share a story with Mindset Coders.',
    'fund': "I would like to fund a young innovator through the Innovators' Circle.",
    'equip': "I would like to equip a young innovator through the Innovators' Circle.",
    'mentor': "I would like to mentor a young innovator through the Innovators' Circle.",
    'circle-partner': "I would like to partner with the Innovators' Circle.",
}

# Shown only after a story has been stored, or after the spam trap has
# silently swallowed the submission
STORY_SUCCESS_MESSAGE = 'Thank you for sharing your story. We will read it and may contact you before anything is published.'
LINKEDIN_URL = 'https://www.linkedin.com/company/mindsetcoders/'
LINKEDIN_POSTS = []

# The Mindset Edit, the blog, in one place so every page says the same thing
THE_MINDSET_EDIT_NAME = 'The Mindset Edit'
THE_MINDSET_EDIT_TAGLINE = "Education. Technology. And everything we're not asking enough questions about."
THE_MINDSET_EDIT_INTRO = 'Stories, ideas and perspectives on learning, innovation and human potential, from Africa to the world.'
THE_MINDSET_EDIT_EMPTY_STATE = 'Our first post is on the way.'
BLOG_CATEGORIES = Post.CATEGORY_CHOICES
DECLINE_EMAIL_SUBJECT = 'Your application for {role} at Mindset Coders'
DECLINE_EMAIL_BODY = """Dear {name},

Thank you for applying for the {role} position at Mindset Coders and for the time you took to apply.

After careful review, we will not be taking your application forward at this time. We appreciate your interest in our work and wish you every success.

Kind regards,
Mindset Coders"""


def get_open_careers():
    closed_slugs = set(CareerRoleState.objects.filter(is_open=False).values_list('slug', flat=True))
    return [role for role in CAREERS if role['slug'] not in closed_slugs]


def get_current_stage(today=None):
    """Determine the current stage of the STEAM Experience from Africa/Kampala time.

    States: before the start, Discover, Build, Christmas break, Innovate, ended.
    """
    if today is None:
        today = timezone.now().astimezone(ZoneInfo('Africa/Kampala')).date()
    elif isinstance(today, datetime):
        today = today.astimezone(ZoneInfo('Africa/Kampala')).date()

    if today < date(2026, 11, 23):
        return {'state': 'before', 'line': '', 'is_running': False, 'is_ended': False}
    if today <= date(2026, 11, 29):
        return {'state': 'discover', 'line': 'Now running: Discover, 23 to 27 November', 'is_running': True, 'is_ended': False}
    if today <= date(2026, 12, 20):
        return {'state': 'build', 'line': 'Now running: Build, 30 November to 18 December', 'is_running': True, 'is_ended': False}
    if today <= date(2027, 1, 3):
        return {'state': 'break', 'line': 'Innovate starts 4 January', 'is_running': True, 'is_ended': False}
    if today <= date(2027, 1, 29):
        return {'state': 'innovate', 'line': 'Now running: Innovate, 4 to 29 January', 'is_running': True, 'is_ended': False}
    return {'state': 'ended', 'line': '', 'is_running': False, 'is_ended': True}


# The Home hero slides live in one list so a photo can be swapped by name.
# Each entry carries the static path, alt text, real pixel size and the
# object position that keeps the subject in frame. The mobile position is
# used only on phones, so the wider crops stay untouched above 640px.
HERO_SLIDES = [
    {
        'image': 'images/hero-photo.jpg',
        'alt': 'A young learner at a laptop with a facilitator helping during a Scratch coding session',
        'width': 900,
        'height': 600,
        'position': 'center',
        'mobile_position': '88% center',
    },
    {
        'image': 'images/mindset-learn.jpg',
        'alt': 'Learners working together at computers during a coding session, with a teacher helping',
        'width': 900,
        'height': 600,
        'position': 'center',
        'mobile_position': '75% center',
    },
    {
        'image': 'images/schools.jpg',
        'alt': 'A schoolgirl in uniform standing beside a wooden robot with a solar panel',
        'width': 900,
        'height': 600,
        'position': 'center 35%',
        'mobile_position': '90% center',
    },
    {
        'image': 'images/global-wro.jpg',
        'alt': 'A participant holding a photo frame next to the WRO Uganda mascot at the Uganda National Championship',
        'width': 900,
        'height': 600,
        'position': 'center',
        'mobile_position': '72% center',
    },
]


# Create your views here.
def home(request):
    stage_info = get_current_stage()
    return render(
        request,
        'home.html',
        {
            'steam_public': settings.STEAM_EXPERIENCE_PUBLIC,
            'steam_stage': stage_info,
            'current_stage_line': stage_info['line'],
            'hero_slides': HERO_SLIDES,
        },
    )

def mindset_learn(request):
    return render(request, 'mindset_learn.html')

def about(request):
    return render(request, 'about.html')

def contact(request):
    if request.method == 'POST':
        if request.POST.get('website', '').strip():
            messages.success(request, "Thanks for reaching out! We'll be in touch soon.")
            return redirect('contact')
        form_timestamp = request.POST.get('form_timestamp', '')
        form = ContactForm(request.POST)
        if not is_form_timestamp_valid(form_timestamp):
            form.add_error(
                None,
                'Please check your details and send it again.',
            )
            form_timestamp = create_form_timestamp()
        elif form.is_valid() and contact_rate_limit_exceeded(request):
            form.add_error(
                None,
                'Please wait a while before sending another message.',
            )
        elif form.is_valid():
            # Keep the message so the team can read it and mark it handled in the admin
            try:
                contact_message = ContactMessage.objects.create(
                    name=form.cleaned_data['name'],
                    email=form.cleaned_data['email'],
                    phone=form.cleaned_data['phone'],
                    role=form.cleaned_data['role'],
                    message=form.cleaned_data['message'],
                )
            except Exception:
                # Saving failed, so keep the typed input and ask the sender to retry
                messages.error(request, "Sorry, we could not send your message. Please try again in a moment.")
            else:
                # Notify the team, but never let the email change the outcome above
                team_url = request.build_absolute_uri('/team/messages/')
                try:
                    send_contact_notification(contact_message, team_url)
                except Exception:
                    logger.exception("Failed to send contact notification")
                messages.success(request, "Thanks for reaching out! We'll be in touch soon.")
                return redirect('contact')
    else:
        form_timestamp = create_form_timestamp()
        starter = TOPIC_STARTERS.get(request.GET.get('topic', ''))
        initial = {}
        if starter and 'message' in ContactForm.base_fields:
            # Only ever pre-fill an empty message box
            initial = {'message': starter}
        form = ContactForm(initial=initial)
    return render(
        request,
        'contact.html',
        {'form': form, 'form_timestamp': form_timestamp},
    )

def global_opportunities(request):
    return render(request, 'global_opportunities.html')

def for_schools(request):
    return render(request, 'for_schools.html')

def partners(request):
    return render(request, 'partners.html')

def innovators_circle(request):
    return render(request, 'innovators_circle.html')

def university_preparation(request):
    return render(request, 'university_preparation.html')

def privacy(request):
    """The privacy page. It reads from settings and the environment only, so it needs no database."""
    return render(request, 'privacy.html')

CAREERS = [
    {
        'slug': 'associate-stem-instructors',
        'apply_anchor': 'apply',
        'apply_event': 'apply-instructor',
        'title': 'Associate STEM Instructors',
        'chips': ['Part-Time', 'Entry-Level', 'Kampala'],
        'intro': 'Mindset Coders is expanding its team of instructors passionate about technology, education and inspiring the next generation of innovators.',
        'lead_in': 'We are looking for enthusiastic, reliable and curious individuals interested in teaching children and young people in the following areas:',
        'areas': [
            {
                'name': 'Coding and software programming',
                'icon': 'fa-solid fa-laptop-code',
            },
            {
                'name': 'Robotics and electronics',
                'icon': 'fa-solid fa-robot',
            },
            {
                'name': 'Foundational STEM education',
                'icon': 'fa-solid fa-flask',
            },
            {
                'name': 'Design thinking and innovation',
                'icon': 'fa-solid fa-lightbulb',
            },
        ],
        'who_should_apply': [
            'Recent graduates and early-career professionals in STEM, computer science, engineering, IT, education or related fields.',
            'Individuals with practical technical skills and a willingness to learn.',
            'Individuals who enjoy working with children and young people.',
            'Reliable, punctual and proactive individuals with strong communication skills.',
            'Individuals available for scheduled weekday and/or weekend teaching assignments.',
        ],
        'experience_note': 'Previous teaching experience is an advantage but is not mandatory.',
        'offers': [
            'Instructor training and professional development.',
            'Access to structured curricula and teaching resources.',
            'Practical experience delivering STEM education programmes.',
            'Paid teaching assignments.',
            'Opportunities for professional growth within Mindset Coders.',
        ],
        'closing_paragraph': 'This is a part-time, assignment-based opportunity for individuals who are committed to learning, delivering quality work and growing with an ambitious education technology company.',
        'location': 'Kampala, Uganda',
        'apply_heading': 'How to apply',
        'apply_text': 'Send your CV and a brief introduction highlighting your technical skills, interests and availability to info@mindset-group.org.',
        'apply_email': 'info@mindset-group.org',
        'apply_subject': 'Associate STEM Instructor Application',
        'sign_off': 'Mindset Coders | BIG IDEAS START HERE',
    },
    {
        'slug': 'marketing-communications',
        'apply_anchor': 'apply-marketing',
        'apply_event': 'apply-marketing',
        'title': 'Junior Associate, Marketing & Communications',
        'chips': ['Full-Time', 'Early Career', 'Kampala'],
        'intro': 'Are you creative, curious and passionate about digital marketing, technology and storytelling?',
        'intro_secondary': 'Mindset Coders is looking for a proactive individual to help us grow our brand, market our products and tell the stories behind our work in STEM education.',
        'duties_heading': 'What you will do',
        'duties': [
            'Create engaging digital content, including graphics, photos and videos.',
            'Manage our social media platforms.',
            'Plan and execute marketing campaigns.',
            'Promote our products, programmes and events.',
            'Support lead generation and track marketing performance.',
        ],
        'who_should_apply': [
            'Recent graduates and early-career professionals in Marketing, Communications, Multimedia, Business or related fields.',
            'Creative individuals with practical content creation and video editing skills.',
            'Individuals familiar with social media platforms and digital marketing tools.',
            'Strong communicators who are proactive, organised, reliable and willing to learn.',
        ],
        'experience_note': 'A strong portfolio and practical skills are highly valued.',
        'location': 'Kyanja, Kampala',
        'apply_heading': 'How to apply',
        'apply_text': 'Send your CV, a brief introduction and samples of your work to info@mindset-group.org.',
        'apply_email': 'info@mindset-group.org',
        'apply_subject': 'Marketing & Communications Associate Application',
        'sign_off': 'Mindset Coders | BIG IDEAS START HERE',
    },
    {
        'slug': 'rd-prototyping-associate',
        'apply_anchor': 'apply-rd',
        'apply_event': 'apply-rd',
        'title': 'R&D and Prototyping Associate',
        'chips': [
            'Full-time', 'Kyanja', 'Kampala',
            'Robotics', 'Electronics', 'CAD', '3D Printing',
        ],
        'intro': 'Are you passionate about building, experimenting and turning ideas into real products? Mindset Coders is looking for a hands-on, innovative and technically skilled individual to join our Research and Product Development team.',
        'duties_heading': 'What you will do',
        'duties': [
            'Design, build and test educational robotics and STEAM products.',
            'Work with 3D printing, laser engraving and digital fabrication equipment.',
            'Develop Arduino and ESP32-based systems.',
            'Support product innovation, prototyping and local manufacturing.',
        ],
        'who_heading': 'What we are looking for',
        'who_should_apply': [
            'Experience in electronics, robotics or embedded systems.',
            'Knowledge of CAD and digital fabrication.',
            'Strong practical problem-solving skills.',
            'Creativity, initiative and a genuine passion for building things.',
        ],
        'closing_paragraph': 'Employment: Full-time, office-based. Recent graduates and talented self-taught innovators are encouraged to apply.',
        'location': 'Kyanja, Kampala, Uganda',
        'apply_heading': 'How to apply',
        'apply_text': 'Show us what you have built. Applicants should submit a CV and a portfolio of practical projects they have developed.',
        'apply_email': 'info@mindset-group.org',
        'apply_subject': 'R&D and Prototyping Associate Application',
        'portfolio_hint': 'Include a link to your portfolio of practical projects.',
        'sign_off': 'Mindset Coders | BIG IDEAS START HERE',
    },
]

def careers(request):
    """The careers page advertising open roles."""
    return render(request, 'careers.html', {'careers': get_open_careers()})


def careers_apply(request):
    open_roles = get_open_careers()
    role_choices = [(role['title'], role['title']) for role in open_roles]
    requested_role = request.GET.get('role', '')
    closed_role = requested_role in {role['title'] for role in CAREERS} and requested_role not in dict(role_choices)
    if request.method == 'POST':
        form = JobApplicationForm(request.POST, role_choices=role_choices)
        submitted_role = request.POST.get('role', '')
        submitted_closed_role = (
            submitted_role in {role['title'] for role in CAREERS}
            and submitted_role not in dict(role_choices)
        )
        if submitted_closed_role:
            closed_role = True
        form_timestamp = request.POST.get('form_timestamp', '')
        if not is_form_timestamp_valid(form_timestamp):
            try:
                form.add_error(
                    None,
                    'Please check your details and send it again.',
                )
            except Error as error:
                logger.warning(
                    'Job application validation failed (%s)',
                    type(error).__name__,
                )
                form.add_error(
                    None,
                    'Sorry, your application could not be saved. Please try again in a moment.',
                )
            form_timestamp = create_form_timestamp()
        else:
            try:
                form_is_valid = form.is_valid()
            except Error as error:
                logger.warning(
                    'Job application validation failed (%s)',
                    type(error).__name__,
                )
                form.add_error(
                    None,
                    'Sorry, your application could not be saved. Please try again in a moment.',
                )
                form_timestamp = create_form_timestamp()
                form_is_valid = False
            if submitted_closed_role:
                form.add_error(
                    'role',
                    'This position is no longer accepting applications. Please choose an open role.',
                )
                form_is_valid = False
            if form_is_valid:
                if contact_rate_limit_exceeded(request):
                    form.add_error(
                        None,
                        'Please wait a while before submitting another application.',
                    )
                else:
                    try:
                        form.save()
                    except Error as error:
                        logger.warning(
                            'Job application save failed (%s)',
                            type(error).__name__,
                        )
                        form.add_error(
                            None,
                            'Sorry, your application could not be saved. Please try again in a moment.',
                        )
                        form_timestamp = create_form_timestamp()
                    else:
                        messages.success(request, 'Your application has been received.')
                        return redirect('careers_apply')
    else:
        initial = (
            {'role': requested_role}
            if requested_role in dict(role_choices)
            else {}
        )
        form = JobApplicationForm(
            initial=initial,
            role_choices=role_choices,
        )
        form_timestamp = create_form_timestamp()

    return render(request, 'careers_apply.html', {
        'form': form,
        'form_timestamp': form_timestamp,
        'closed_role': closed_role,
        'open_roles': open_roles,
        'portfolio_hint': next(
            (role['portfolio_hint'] for role in open_roles if role.get('portfolio_hint')),
            '',
        ),
        'portfolio_hint_role': next(
            (role['title'] for role in open_roles if role.get('portfolio_hint')),
            '',
        ),
    })


def _job_application_queryset(request):
    stored_roles = JobApplication.objects.order_by().values_list(
        'role',
        flat=True,
    ).distinct()
    roles = list(dict.fromkeys(
        [role['title'] for role in CAREERS] + list(stored_roles)
    ))
    filter_form = JobApplicationFilterForm(
        request.GET or None,
        roles=roles,
    )
    applications = JobApplication.objects.select_related(
        'handled_by'
    ).order_by('-created_at', '-pk')
    export_query = ''
    if filter_form.is_valid():
        filters = filter_form.cleaned_data
        if filters['role']:
            applications = applications.filter(role=filters['role'])
        if filters['status']:
            applications = applications.filter(status=filters['status'])
        if filters['informed'] == 'declined_uninformed':
            applications = applications.filter(status='declined', informed_at__isnull=True)
        export_query = urlencode({
            key: value
            for key, value in filters.items()
            if value
        })
    return filter_form, applications, export_query


@private_team_page
def team_applications(request):
    denied = _require_permission(request, 'core.manage_team')
    if denied:
        return denied
    filter_form, applications, export_query = _job_application_queryset(request)
    counts = {row['role']: row['total'] for row in JobApplication.objects.values('role').annotate(total=Count('pk'))}
    state_by_slug = dict(CareerRoleState.objects.values_list('slug', 'is_open'))
    page = Paginator(applications, 50).get_page(request.GET.get('page'))
    previous_params = request.GET.copy()
    next_params = request.GET.copy()
    previous_params['page'] = (
        page.previous_page_number() if page.has_previous() else 1
    )
    next_params['page'] = page.next_page_number() if page.has_next() else page.number
    return render(request, 'team/applications.html', {
        'page_title': 'Applications',
        'filter_form': filter_form,
        'applications': page,
        'export_query': export_query,
        'previous_query': previous_params.urlencode(),
        'next_query': next_params.urlencode(),
        'role_states': [
            {'role': role, 'is_open': state_by_slug.get(role['slug'], True), 'count': counts.get(role['title'], 0)}
            for role in CAREERS
        ],
    })


@private_team_page
@require_http_methods(['GET', 'POST'])
def team_application_detail(request, pk):
    denied = _require_permission(request, 'core.manage_team')
    if denied:
        return denied
    application = get_object_or_404(
        JobApplication.objects.select_related('handled_by'),
        pk=pk,
    )
    if request.method == 'POST':
        if request.POST.get('action') == 'informed':
            if application.status == 'declined' and application.informed_at is None:
                application.informed_at = timezone.now()
                application.save(update_fields=['informed_at'])
                record_audit_event('application_informed', user=request.user, object_type='JobApplication', object_id=application.pk, detail='Applicant informed')
                messages.success(request, 'Applicant marked as informed.')
            return redirect('team_application_detail', pk=application.pk)
        status_form = JobApplicationStatusForm(request.POST)
        if status_form.is_valid():
            changed = False
            with transaction.atomic():
                application = get_object_or_404(
                    JobApplication.objects.select_for_update(),
                    pk=pk,
                )
                new_status = status_form.cleaned_data['status']
                if application.status != new_status:
                    application.status = new_status
                    application.handled_by = request.user
                    application.save(update_fields=['status', 'handled_by'])
                    changed = True
                    record_audit_event(
                        'job_application_status_changed',
                        user=request.user,
                        object_type='JobApplication',
                        object_id=application.pk,
                        detail='Application status changed to {}'.format(
                            application.get_status_display()
                        ),
                    )
            if changed:
                messages.success(request, 'Application status updated.')
            return redirect(
                'team_application_detail',
                pk=application.pk,
            )
    else:
        status_form = JobApplicationStatusForm(
            initial={'status': application.status}
        )
    subject = DECLINE_EMAIL_SUBJECT.format(name=application.full_name, role=application.role)
    body = DECLINE_EMAIL_BODY.format(name=application.full_name, role=application.role)
    return render(request, 'team/application_detail.html', {
        'page_title': 'Application',
        'application': application,
        'cv_link_is_http': application.cv_link.lower().startswith(('http://', 'https://')),
        'status_form': status_form,
        'decline_subject': subject,
        'decline_body': body,
        'mailto_url': 'mailto:{}?subject={}&body={}'.format(quote(application.email, safe='@'), quote(subject), quote(body)),
        'is_owner': request.user.groups.filter(name='Owner').exists(),
    })


@private_team_page
@require_http_methods(['GET', 'POST'])
def team_application_delete(request, pk):
    if not request.user.groups.filter(name='Owner').exists():
        return render(request, 'team/denied.html', {'page_title': 'No access'}, status=403)
    application = get_object_or_404(JobApplication, pk=pk)
    if request.method == 'POST' and request.POST.get('confirmed') == 'true':
        application_id = application.pk
        with transaction.atomic():
            application.delete()
            record_audit_event('application_deleted', user=request.user, object_type='JobApplication', object_id=application_id, detail='Application deleted')
        messages.success(request, 'Application deleted.')
        return redirect('team_applications')
    return render(request, 'team/application_delete_confirm.html', {'page_title': 'Delete application', 'application': application})


@private_team_page
@require_POST
def team_career_role_toggle(request, slug):
    denied = _require_permission(request, 'core.manage_team')
    if denied:
        return denied
    role = next((item for item in CAREERS if item['slug'] == slug), None)
    if role is None:
        raise Http404
    state, _created = CareerRoleState.objects.get_or_create(slug=slug)
    target_open = request.POST.get('is_open') == 'true'
    if state.is_open != target_open:
        state.is_open = target_open
        state.updated_by = request.user
        state.save(update_fields=['is_open', 'updated_by', 'updated_at'])
        action = 'career_role_reopened' if target_open else 'career_role_filled'
        record_audit_event(action, user=request.user, object_type='CareerRoleState', object_id=slug, detail='Role {}'.format('reopened' if target_open else 'marked filled'))
    return redirect('team_applications')


def _csv_safe_value(value):
    value = str(value or '')
    if value.lstrip(' \t\r\n')[:1] in ('=', '+', '-', '@'):
        return "'{}".format(value)
    return value


@private_team_page
def team_applications_export(request):
    denied = _require_permission(request, 'core.manage_team')
    if denied:
        return denied
    _filter_form, applications, _export_query = _job_application_queryset(request)
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="applications.csv"'
    writer = csv.writer(response)
    writer.writerow((
        'Date',
        'Name',
        'Role',
        'Email',
        'Phone',
        'CV link',
        'Note',
        'Consent',
        'Status',
        'Handled by',
    ))
    for application in applications.iterator():
        handled_by = ''
        if application.handled_by:
            handled_by = (
                application.handled_by.get_full_name()
                or application.handled_by.get_username()
            )
        writer.writerow(_csv_safe_value(value) for value in (
            timezone.localtime(application.created_at).strftime(
                '%Y-%m-%d %H:%M:%S %Z'
            ),
            application.full_name,
            application.role,
            application.email,
            application.phone,
            application.cv_link,
            application.note,
            'Yes' if application.consent else 'No',
            application.get_status_display(),
            handled_by,
        ))
    return response


def refund_policy(request):
    """Render the refund policy using the STEAM Experience publication setting."""
    is_public = getattr(settings, 'STEAM_EXPERIENCE_PUBLIC', False)
    response = render(request, 'refund_policy.html', {
        'is_public': is_public,
        'hide_umami': not is_public,
    })
    if not is_public:
        response['X-Robots-Tag'] = 'noindex, nofollow'
    return response

# Everything the STEAM Experience page can say beyond the copy that is
# already part of the page itself. Every key stays empty until the team
# fills it in, and the page hides any section whose value is still empty,
# so it always looks finished while the details are being prepared.

STEAM_EXPERIENCE = {
    'age_range': 'Ages 8 to 19',
    'age_groups': [
        'Juniors: 8 to 11 years',
        'Explorers: 12 to 14 years',
        'Young Innovators: 15 to 19 years',
    ],
    'start_date': '23 November 2026',
    'end_date': '29 January 2027',
    'schedule': 'Monday to Friday, 8:00 am to 1:00 pm',
    'duration': 'Eight teaching weeks',
    'classes_resume': 'Classes resume on Monday, 4 January 2027.',
    'pathway_note': 'The programme follows the Discover, Build, Innovate pathway across eight teaching weeks.',
    'venues': ['Amreena Mall, Level 3, Room 304, Kyanja Ring Road'],
    'price': 'UGX 150,000 per week. Discover UGX 150,000. Build UGX 450,000. Innovate UGX 600,000. Complete journey (8 weeks) UGX 1,200,000.',
    'payment_options': 'Choose how to pay when you register: Mobile Money or cash at the venue.',
    'cash_instructions': 'Pay the fee in cash at Mindset Coders HQ, Amreena Mall, Level 3, Room 304, Kyanja Ring Road, Kampala. Office hours Monday to Friday, 8:00 AM to 1:00 PM. Call 0752064343 for payment assistance.',
    'cash_hold_note': '',
    'discount_note': 'Registering more than one child? Contact our team to arrange your 10% sibling discount before making payment.',
    'spaces_note': 'Spaces are limited.',
    'gallery': [
        {'file': 'images/gallery-1.jpg', 'alt': 'Boys assembling a LEGO robot in the computer lab'},
        {'file': 'images/gallery-3.jpg', 'alt': 'A boy coding at a computer with an electronics rig beside him'},
        {'file': 'images/gallery-4.jpg', 'alt': 'A facilitator guiding learners as they code on laptops'},
        {'file': 'images/gallery-5.jpg', 'alt': 'A team of children presenting their project on stage'},
        {'file': 'images/gallery-6.jpg', 'alt': 'A young boy typing on a laptop'},
        {'file': 'images/gallery-8.jpg', 'alt': 'A young child working on a laptop'},
        {'file': 'images/gallery-9.jpg', 'alt': 'A learner connects wires to a circuit board during a hands-on experiment'},
        {'file': 'images/gallery-10.jpg', 'alt': 'Learners coding at desktop computers while facilitators assist'},
        {'file': 'images/gallery-11.jpg', 'alt': 'Learners and a facilitator work together on an electronics project'},
        {'file': 'images/gallery-12.jpg', 'alt': 'Two learners work together on an electronic circuit'},
        {'file': 'images/gallery-13.jpg', 'alt': 'A learner speaks into a microphone as a facilitator holds it at an event'},
    ],
    'experience_cards': [
        {
            'title': 'Robotics and Engineering',
            'text': 'Children assemble, experiment with and build robots while learning about mechanical systems, electronics, sensors and engineering principles.',
            'icon': 'fa-robot',
            'image': 'images/steam-robotics.jpg',
            'alt': 'Robotics and engineering activity',
        },
        {
            'title': 'AI and Coding',
            'text': 'Children explore artificial intelligence, computational thinking and coding, discovering how technology works and how they can use it to create solutions.',
            'icon': 'fa-brain',
            'image': 'images/steam-ai.jpg',
            'alt': 'Artificial intelligence and coding activity',
        },
        {
            'title': 'Creative Arts and Design',
            'text': 'Children explore creativity through design thinking, visual arts, experimentation and hands-on creative projects.',
            'icon': 'fa-palette',
            'image': 'images/steam-arts.jpg',
            'alt': 'Two learners presenting a tabletop project at an event',
        },
        {
            'title': 'Entrepreneurship and Innovation',
            'text': 'Children learn to identify problems, develop ideas, create prototypes and present their solutions with confidence.',
            'icon': 'fa-lightbulb',
            'image': 'images/steam-innovation.jpg',
            'alt': 'Entrepreneurship and innovation activity',
        },
    ],
    'project_examples': [
        {'text': 'A working robot or robotic prototype', 'icon': 'fa-robot'},
        {'text': 'A coding or AI-powered project', 'icon': 'fa-code'},
        {'text': 'A creative design or artwork', 'icon': 'fa-palette'},
        {'text': 'An innovation prototype', 'icon': 'fa-lightbulb'},
        {'text': 'A presentation explaining their idea', 'icon': 'fa-person-chalkboard'},
    ],
    # Optional payment note shown with the registration details.
    'payment_note': None,
    'contact_hours': 'Monday to Saturday, 8:00 am to 6:00 pm',
    'contact_phone': '+256 752 064343',
    'safety_note': None,
    'passport_note': [
        'Every learner gets an M-Pass, their personal STEAM Learning Passport.',
        'Through M-Pass, children document their projects, reflect on their learning and build a portfolio of evidence showing how their skills develop.',
        "Parents get a window into their child's learning journey, not just a certificate at the end.",
    ],
    'inclusions': [
        'Kits for use during the Build stage',
        'A kit to take home in the Innovate stage',
        'Snacks provided',
        'A showcase at the end of each level',
        'A certificate for each level completed',
        'Hands-on STEAM learning sessions',
        'Robotics and technology activities',
        'Practical creative projects',
        'Access to the M-Pass learning passport',
        'Facilitator guidance',
        'Project documentation and portfolio development',
    ],
    # The three stages of the holiday journey, in order. The page draws one
    # card per stage and one week block per week, so weeks must stay a number.
    'stages': [
        {
            'name': 'Discover',
            'key': 'discover',
            'weeks': 1,
            'dates': '23 to 27 November 2026',
            'fee': 'UGX 150,000',
            'blurb': 'Children explore different STEAM disciplines, experiment with ideas and discover their interests.',
            'note': None,
        },
        {
            'name': 'Build',
            'key': 'build',
            'weeks': 3,
            'dates': '30 November to 18 December 2026',
            'fee': 'UGX 450,000',
            'blurb': 'Children move into practical projects, building robots, experimenting with AI and developing their creative and technical skills.',
            'note': 'Kits for use during the Build stage',
        },
        {
            'name': 'Innovate',
            'key': 'innovate',
            'weeks': 4,
            'dates': '4 to 29 January 2027',
            'fee': 'UGX 600,000',
            'blurb': 'Children apply what they have learned to develop solutions, create projects and present their innovations.',
            'note': 'A kit to take home in the Innovate stage',
        },
    ],
    # The pause between two stages. The page places the marker right after
    # the stage whose name matches "after", and leaves a gap in the week bar.
    'break': {
        'label': 'Christmas break',
        'dates': '21 December 2026 to 3 January 2027',
        'after': 'Build',
    },
    # The price for taking the whole pathway in one payment.
    'full_journey': {
        'fee': 'UGX 1,200,000',
        'note': 'when paid upfront',
        'saving': '',
    },
    'faq': [
        {
            'question': 'What age groups can participate?',
            'answer': 'Learners aged 8 to 19 can take part, in three groups: Juniors (8 to 11 years), Explorers (12 to 14 years) and Young Innovators (15 to 19 years). Activities are differentiated by age and ability.',
        },
        {
            'question': 'Does my child need prior coding or robotics experience?',
            'answer': 'No prior coding, robotics or AI experience is required. However, every learner must begin with the Discover stage before progressing to Build and Innovate. This ensures everyone develops the necessary foundation.',
        },
        {
            'question': 'Can my child register for just one stage?',
            'answer': 'Every learner begins with the Discover stage, then continues to Build and Innovate. You can register stage by stage, or choose the complete journey.',
        },
        {
            'question': 'Can my child participate in the complete programme?',
            'answer': 'Yes. The complete journey is UGX 1,200,000 when paid upfront.',
        },
        {
            'question': 'What happens during the Christmas break?',
            'answer': 'There are no classes from 21 December 2026 to 3 January 2027. Classes resume on Monday, 4 January 2027.',
        },
        {
            'question': 'Are learning materials and robotics kits included?',
            'answer': 'Kits are used during the Build stage, and learners take a kit home in the Innovate stage. No additional purchases are required. The programme fee covers the learning experience and required materials.',
        },
        {
            'question': 'What will my child take home?',
            'answer': 'A kit to take home in the Innovate stage, a certificate for each level completed, and their M-Pass record of their projects.',
        },
        {
            'question': 'Can I register more than one child?',
            'answer': 'Yes. Register each child on the registration page.',
        },
        {
            'question': 'Are there sibling discounts?',
            'answer': 'Registering more than one child? Contact our team to arrange your 10% sibling discount before making payment.',
        },
        {
            'question': 'How do I pay?',
            'answer': 'Choose Mobile Money or cash at the venue. For Mobile Money, dial *244*9#. Merchant code: 125730 (Mindset Coders Uganda).',
        },
        {
            'question': 'What happens if my child misses a session?',
            'answer': '',
        },
        {
            'question': 'Where is Mindset located?',
            'answer': 'Amreena Mall, Level 3, Room 304, Kyanja Ring Road.',
        },
    ],
}

def steam_experience(request):
    """The STEAM Experience holiday program landing page."""
    is_public = settings.STEAM_EXPERIENCE_PUBLIC
    stage_info = get_current_stage()
    response = render(request, 'steam_experience.html', {
        'content': STEAM_EXPERIENCE,
        'is_public': is_public,
        'current_stage': stage_info,
        'current_stage_line': stage_info['line'],
        'event_description': 'Give your child a holiday filled with robotics, artificial intelligence, coding, creative arts and entrepreneurship. Join the Mindset STEAM Experience in Kampala.',
        # Analytics stay off while the page is not public yet
        'hide_umami': not is_public,
    })
    if not is_public:
        # Hidden until launch, so search engines leave it alone
        response['X-Robots-Tag'] = 'noindex, nofollow'
    return response


# Shop page products: adding one entry here adds one product tile on the page.
SHOP_BOOKS = [
    {
        'slug': '21st-century-skills-book-bundle',
        'name': '21st Century Skills Book Bundle',
        'tagline': 'Small minds. Big ideas. Future-ready skills.',
        'price': 65000,
        'previous_price': 75000,
        'show_previous_price': True,
        'image_width': 766,
        'image_height': 381,
        'image_fit': 'contain',
        'tag': 'Christmas offer',
        'orderable': True,
        'note': 'Available on a pre-order basis. Delivery is not included in the price.',
        'includes': [
            'Critical Thinking for Kids',
            'Artificial Intelligence & Machine Learning for Kids',
            'Money Smart Kids',
        ],
        'intro': 'Three Mindset Coders books in one bundle, for curious young minds who love to think, ask questions and try new ideas. The bundle is available on a pre-order basis. Delivery is not included in the price.',
        'sections': [
            {'heading': 'What is included', 'items': [
                'Critical Thinking for Kids.',
                'Artificial Intelligence & Machine Learning for Kids.',
                'Money Smart Kids.',
            ]},
        ],
        'closing': 'Small minds. Big ideas. Future-ready skills.',
    },
    {
        'slug': 'science-experiments-for-kids',
        'name': '50 Fun Science Experiments for Kids',
        'tagline': 'Little Scientists. Big Discoveries. Endless Curiosity.',
        'ages': '6 to 16 years',
        'price': 35000,
        'previous_price': 45000,
        'show_previous_price': True,
        'image_width': 900,
        'image_height': 600,
        'tag': 'Christmas offer',
        'intro': 'Turn everyday moments into exciting scientific discoveries! Designed for curious young minds aged 6 to 16 years, this book introduces children to the fascinating world of science through 50 fun, hands-on experiments using everyday, easily accessible materials. From exploring chemical reactions to discovering how things move, children are encouraged to ask questions, make predictions, experiment and understand the science behind everyday phenomena, beyond the classroom.',
        'sections': [
            {'heading': "What's inside", 'items': [
                '50 engaging, hands-on science experiments.',
                'Three progressive difficulty levels.',
                'Easy-to-follow, step-by-step activities.',
                'Experiments using affordable, everyday materials.',
                'Opportunities for independent and collaborative learning.',
                'Exciting challenges that encourage curiosity and exploration.',
            ]},
            {'heading': 'Skills your child will develop', 'items': [
                'Critical thinking and problem-solving.', 'Creativity and innovation.',
                'Scientific reasoning and observation.', 'Confidence and independent learning.',
                'Curiosity and investigative skills.',
            ]},
            {'heading': 'Perfect for', 'items': [
                'Children aged 6 to 16 years.',
                'Parents looking for meaningful screen-free activities.',
                'Holiday learning and family bonding.',
                'Teachers, schools and homeschooling families.',
                'Science and STEAM clubs.',
            ]},
        ],
        'closing': "Developed by Mindset Coders, this book supports our Discover, Build and Innovate (DBI) learning pathway, empowering children to become active explorers, creative thinkers and confident innovators. Adult supervision is recommended where necessary. You don't need an expensive science laboratory to raise a curious scientist. Sometimes, the greatest discoveries begin right at home. Discover. Build. Innovate. Unlocking Potential with Mindset Coders.",
    },
    {
        'slug': 'critical-thinking-for-kids',
        'name': 'Critical Thinking for Kids: Adventures with Kato and Zuri',
        'tagline': "Don't just teach children what to think. Teach them how to think.",
        'ages': '8 to 12 years',
        'price': 25000,
        'previous_price': 35000,
        'show_previous_price': True,
        'image_width': 900,
        'image_height': 900,
        'tag': 'Christmas offer',
        'intro': 'In a world where information is everywhere, the ability to think independently, ask meaningful questions and solve problems is more important than ever. Designed for children aged 8 to 12 years, this engaging activity workbook takes young learners on an exciting adventure with Kato, Zuri and Byte, their friendly robot learning companion. Through relatable scenarios, fun puzzles and real-world challenges, children learn to explore different perspectives, make informed decisions and develop creative solutions.',
        'sections': [
            {'heading': "What's inside", 'items': [
                '40 fun activities and brain challenges.', 'Logic puzzles and problem-solving games.',
                'Relatable, locally contextualised scenarios.', 'Hands-on activities and creative projects.',
                'Reflection exercises and mini challenges.',
                'Engaging characters that make learning enjoyable.',
            ]},
            {'heading': 'Skills your child will develop', 'items': [
                'Critical and logical thinking.', 'Creative problem-solving.', 'Decision-making.',
                'Observation and analytical skills.', 'Independent thinking.',
                'Confidence, curiosity and perseverance.',
            ]},
            {'heading': 'Perfect for', 'items': [
                'Children aged 8 to 12 years.', 'Meaningful screen-free learning.',
                'Holiday and after-school activities.',
                'Parents seeking enrichment beyond the school curriculum.',
                'Teachers, schools and homeschooling families.',
            ]},
            {'heading': 'Product details', 'items': [
                'Format: Physical activity workbook.', 'Size: A5.', 'Binding: Staple-bound.',
                'Learning pathway: Discover, DBI Curriculum.', 'Publisher: Mindset Coders.',
            ]},
        ],
        'closing': 'Part of the Mindset Coders Discover, Build and Innovate (DBI) curriculum, this workbook lays the foundation for essential competencies that children need to thrive in an ever-changing world. Because the future belongs not just to children who know the answers, but to those who know how to ask better questions. Unlocking Potential with Mindset Coders.',
    },
    {
        'slug': 'ai-and-machine-learning-for-kids',
        'name': 'Artificial Intelligence & Machine Learning for Kids',
        'tagline': "Today's curious learners. Tomorrow's technology creators.",
        'ages': '7 to 12 years',
        'price': 35000,
        'previous_price': 45000,
        'show_previous_price': True,
        'image_width': 900,
        'image_height': 900,
        'tag': 'Christmas offer',
        'intro': 'Artificial Intelligence is transforming the world our children are growing up in. But how can we help them understand AI beyond simply using it? Designed for children aged 7 to 12 years, this practical and engaging workbook introduces young learners to the exciting world of Artificial Intelligence and Machine Learning through relatable stories, interactive activities and real-world examples. Join Kato, Zuri and Byte on a learning adventure that makes complex technology concepts simple, accessible and fun, with examples that reflect the everyday experiences of African children.',
        'sections': [
            {'heading': 'What will your child learn', 'items': [
                'Discover AI: Understand what artificial intelligence is and how it is used in everyday life.',
                'Explore Data: Learn how machines use information to recognise patterns and make predictions.',
                'Train a Model: Discover how machines learn from examples.',
                'Be Fair and Safe: Explore responsible AI use, fairness, bias and digital safety.',
                'Invent with AI: Imagine creative ways to use AI to solve real-world problems.',
            ]},
            {'heading': 'Skills your child will develop', 'items': [
                'Foundational AI literacy.', 'Computational and logical thinking.',
                'Critical thinking and problem-solving.', 'Data literacy and pattern recognition.',
                'Creativity and innovation.', 'Responsible use of technology.',
            ]},
            {'heading': 'Perfect for', 'items': [
                'Children aged 7 to 12 years.',
                'Beginners with no prior AI or coding experience.',
                'Parents looking to introduce future-ready skills at home.',
                'Schools, teachers and homeschooling families.',
                'Coding, robotics and STEAM clubs.', 'Holiday and after-school learning.',
            ]},
            {'heading': 'Product details', 'items': [
                'Format: Physical activity workbook.',
                'Series: MC Academy, Adventures with Kato, Zuri & Byte.',
                'Level: Beginner.', 'Learning pathway: Discover Stage, DBI Curriculum.',
                'Publisher: Mindset Coders.', 'Language: English.',
            ]},
        ],
        'closing': "Developed with African learners in mind, this workbook makes AI education approachable, relevant and meaningful. Let's raise a generation that doesn't just consume technology but understands it, questions it and creates with it. Discover. Build. Innovate. Unlocking Potential with Mindset Coders.",
    },
    {
        'slug': 'zuri-and-the-toy-that-wouldnt-move',
        'name': "Zuri and the Toy That Wouldn't Move",
        'series': 'Little Minds, Big Ideas, Book 01',
        'tagline': 'Every great innovator begins with a little curiosity.',
        'price': 20000,
        'previous_price': 25000,
        'show_previous_price': True,
        'image_width': 900,
        'image_height': 900,
        'tag': 'Christmas offer',
        'intro': "What happens when Zuri's favourite toy car, Zoom, suddenly stops moving? Instead of giving up, Zuri decides to investigate. Together with Kato, she explores, asks questions, tries different ideas and discovers the importance of perseverance and creative problem-solving. Beautifully illustrated with relatable African characters, this delightful children's storybook introduces young readers to foundational STEAM concepts and essential life skills through the magic of storytelling.",
        'sections': [
            {'heading': 'What makes this book special', 'items': [
                'Beautiful, full-colour illustrations.',
                'Relatable African characters and everyday experiences.',
                'An engaging introduction to problem-solving and engineering thinking.',
                'Simple, child-friendly language.',
                'Meaningful lessons about curiosity, resilience and trying again.',
                'Opportunities for conversations between children, parents and educators.',
            ]},
            {'heading': 'Skills and values it nurtures', 'items': [
                'Curiosity and exploration.', 'Critical thinking.', 'Creative problem-solving.',
                'Observation and investigative skills.', 'Patience and perseverance.',
                'Confidence and a growth mindset.', 'Reading and comprehension.',
            ]},
            {'heading': 'Perfect for', 'items': [
                'Young readers and curious little minds.', 'Bedtime stories and family reading time.',
                'Early childhood and primary school classrooms.',
                'Parents introducing STEAM through storytelling.',
                "School libraries and children's book collections.",
                'Meaningful birthday and holiday gifts.',
            ]},
            {'heading': 'About the series', 'items': [], 'paragraph': 'Little Minds, Big Ideas is a children\'s storybook series by Mindset Coders, designed to nurture curiosity, creativity and an innovative mindset from an early age. Through relatable adventures, everyday challenges and lovable characters, the series helps children discover that they, too, can be thinkers, problem-solvers and innovators.'},
            {'heading': 'Product details', 'items': [
                'Format: Illustrated physical storybook.', 'Series: Little Minds, Big Ideas.',
                'Edition: Book 01.', 'Language: English.',
                'Learning framework: DBI Curriculum, Discover, Build and Innovate.',
                'Publisher: Mindset Coders.',
            ]},
        ],
        'closing': 'Sometimes, a broken toy is not the end of play. It\'s the beginning of a brilliant idea. Give your child a story that inspires them to think, explore and never stop trying. Big Ideas Start Here.',
    },
]

SHOP_BOOKS_BY_SLUG = {book['slug']: book for book in SHOP_BOOKS}

PRODUCTS = [
    *[{
        **book,
        'is_book': True,
        'orderable': True,
        'display_price': '{:,}'.format(book['price']),
        'display_previous_price': '{:,}'.format(book['previous_price']),
    } for book in SHOP_BOOKS],
    {'name': "Byte's World / Coding Unplugged", 'orderable': False},
    {'name': 'Byte Thinks / AI Unplugged', 'orderable': False},
    {'name': 'RoboBOX', 'orderable': False},
    {'name': 'Robotics kits', 'orderable': False},
    {'name': 'STEAM learning kits', 'orderable': False},
    {'name': 'Teacher resources', 'orderable': False},
    {'name': 'Mission cards and other learning resources', 'orderable': False},
]

# The products a customer can order through the order form: the books
# in SHOP_BOOKS (the bundle first) and nothing else.
ORDERABLE_PRODUCTS = list(SHOP_BOOKS)
ORDERABLE_PRODUCTS_BY_SLUG = {p['slug']: p for p in ORDERABLE_PRODUCTS}


def shop(request):
    products = [dict(product) for product in PRODUCTS]
    for product in products:
        if product.get('is_book'):
            product['image_path'] = 'images/{}.jpg'.format(product['slug'])
            product['image_exists'] = finders.find(product['image_path']) is not None
    return render(request, 'shop.html', {
        'products': products,
        'cart_products': shop_cart_products(),
    })


def shop_cart_products():
    """The orderable products with the names, prices and images the cart shows.

    The cart in the browser keeps only a slug and a quantity, so every price
    the visitor sees comes from here.
    """
    products = []
    for product in ORDERABLE_PRODUCTS:
        item = dict(product)
        item['image_path'] = 'images/{}.jpg'.format(product['slug'])
        item['image_exists'] = finders.find(item['image_path']) is not None
        item['display_price'] = '{:,}'.format(product['price'])
        item['display_previous_price'] = '{:,}'.format(product['previous_price'])
        products.append(item)
    return products


def shop_cart(request):
    return render(request, 'shop_cart.html', {
        'cart_products': shop_cart_products(),
    })


def shop_product_detail(request, slug):
    book = SHOP_BOOKS_BY_SLUG.get(slug)
    if book is None:
        raise Http404
    product = dict(book)
    product['orderable'] = True
    product['image_path'] = 'images/{}.jpg'.format(product['slug'])
    product['image_exists'] = finders.find(product['image_path']) is not None
    return render(request, 'shop_product_detail.html', {
        'product': product,
        'display_price': '{:,}'.format(book['price']),
        'display_previous_price': '{:,}'.format(book['previous_price']),
    })

def impact(request):
    """The impact page, with approved stories grouped by category."""
    stories_by_category = {key: [] for key, _label in Story.CATEGORY_CHOICES}
    try:
        # Evaluated inside the try, so an unreachable database leaves the
        # page rendering with the empty state instead of a server error
        approved_stories = list(Story.objects.filter(approved=True).order_by('-created_at'))
    except (DatabaseError, ImproperlyConfigured):
        logger.exception('Approved stories could not be read for the impact page')
        approved_stories = []
    for story in approved_stories:
        if story.category in stories_by_category:
            stories_by_category[story.category].append(story)
    return render(request, 'impact.html', {'stories_by_category': stories_by_category})

def share_story(request):
    if request.method == 'POST':
        # Spam trap: humans never see this field, so pretend it worked
        # and store nothing at all
        if request.POST.get('website', '').strip():
            messages.success(request, STORY_SUCCESS_MESSAGE)
            return redirect('share_story')
        form = StoryForm(request.POST)
        if form.is_valid():
            # Keep the story so the team can read it and approve it in the admin
            try:
                story = form.save()
            except Exception:
                # Saving failed, so keep the typed text and ask to retry
                messages.error(request, "Sorry, we could not send your story. Please try again in a moment.")
            else:
                # Notify the team, but never let the email change the outcome above
                admin_url = request.build_absolute_uri('/admin/core/story/')
                review_url = request.build_absolute_uri('/review/')
                try:
                    send_contact_notification(story, admin_url, review_url)
                except Exception:
                    logger.exception("Failed to send story notification")
                messages.success(request, STORY_SUCCESS_MESSAGE)
                return redirect('share_story')
    else:
        form = StoryForm()
    return render(request, 'share_story.html', {'form': form})


# ---------------------------------------------------------------------------
# Private team area for reviewing the stories people send in.
#
# Nothing here is linked from the public site, every response asks search
# engines not to index it, and only an active account with the
# core.change_story permission may see a story.

REVIEW_TABS = ('waiting', 'published', 'rejected')

# The login throttle: after this many wrong tries, one IP address and
# username pair waits LOGIN_ATTEMPT_WINDOW seconds before trying again
LOGIN_ATTEMPT_LIMIT = 5
LOGIN_ATTEMPT_WINDOW = 15 * 60
LOGIN_ATTEMPT_MESSAGE = 'Too many tries. Please wait 15 minutes and try again.'


def review_page(view):
    """Keep the team pages private: never cached, never indexed."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        response['X-Robots-Tag'] = 'noindex, nofollow'
        return response
    return never_cache(wrapper)


def _reviewer_has_access(user):
    """Only an active account with the review permission sees stories."""
    return user.is_authenticated and user.is_active and user.has_perm('core.change_story')


def _review_login_url(next_url):
    """The login page with an explicit next parameter."""
    return '{}?{}'.format(reverse('review_login'), urlencode({'next': next_url}))


def _denied_or_login(request):
    """A friendly no for signed in accounts, the login page for everyone else."""
    if request.user.is_authenticated:
        return render(request, '403.html', {'hide_umami': True}, status=403)
    return redirect(_review_login_url(request.get_full_path()))


class ReviewLoginForm(AuthenticationForm):
    """The team login form, with this site's wording for a wrong try."""

    error_messages: ClassVar[dict] = {
        **AuthenticationForm.error_messages,
        'invalid_login': 'That username and password did not match. Please try again.',
    }


def _login_throttle_key(request):
    """One counter for each IP address and username pair."""
    username = request.POST.get('username', '').strip().lower()
    return 'review-login:{}:{}'.format(request.META.get('REMOTE_ADDR', ''), username)


@method_decorator(review_page, name='dispatch')
class ReviewLoginView(LoginView):
    template_name = 'review/login.html'
    authentication_form = ReviewLoginForm
    redirect_authenticated_user = True
    # A login that arrives without a next parameter still lands on the list
    next_page = reverse_lazy('review_list')

    def post(self, request, *args, **kwargs):
        # Too many recent tries: show the message and never check the password
        if cache.get(_login_throttle_key(request), 0) >= LOGIN_ATTEMPT_LIMIT:
            # An unbound form only echoes what was typed, so this request
            # never reaches the password check
            form = self.get_form_class()(initial={'username': request.POST.get('username', '')})
            return self.render_to_response(
                self.get_context_data(form=form, throttle_message=LOGIN_ATTEMPT_MESSAGE)
            )
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        # Count this failed try against the IP address and username pair
        key = _login_throttle_key(self.request)
        cache.set(key, cache.get(key, 0) + 1, LOGIN_ATTEMPT_WINDOW)
        return super().form_invalid(form)

    def form_valid(self, form):
        # A correct login clears the counter, so normal logins never break
        cache.delete(_login_throttle_key(self.request))
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['hide_umami'] = True
        return context


# Django's LogoutView answers any GET with 405, so only POST can log out
review_logout = review_page(LogoutView.as_view(next_page=reverse_lazy('review_login')))


@method_decorator(review_page, name='dispatch')
class ReviewPasswordChangeView(PasswordChangeView):
    """Let a signed in team member change their own password."""
    template_name = 'review/password_change.html'
    # A finished change lands back on the review list
    success_url = reverse_lazy('review_list')

    def dispatch(self, request, *args, **kwargs):
        # Only a signed in account gets here, sent by an explicit login url
        if not request.user.is_authenticated:
            return redirect('{}?{}'.format(
                reverse('review_login'), urlencode({'next': request.get_full_path()})
            ))
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        messages.success(self.request, 'Your password has been changed.')
        # super() saves, keeps this session signed in and redirects
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['hide_umami'] = True
        return context


def _stories_for_tab(tab):
    if tab == 'published':
        return Story.objects.filter(approved=True)
    if tab == 'rejected':
        return Story.objects.filter(rejected=True)
    return Story.objects.filter(approved=False, rejected=False)


def _review_list_context(tab):
    """Everything the review list template needs for one tab."""
    stories = list(_stories_for_tab(tab))
    for story in stories:
        # One editable form per card; the auto_id keeps every id unique
        story.edit_form = ReviewStoryForm(instance=story, auto_id='story{}-id_%s'.format(story.pk))
    return {
        'tab': tab,
        'stories': stories,
        'counts': {
            'waiting': Story.objects.filter(approved=False, rejected=False).count(),
            'published': Story.objects.filter(approved=True).count(),
            'rejected': Story.objects.filter(rejected=True).count(),
        },
        'show_help': tab == 'waiting',
        'hide_umami': True,
    }


@review_page
def review_list(request):
    if not _reviewer_has_access(request.user):
        return _denied_or_login(request)
    tab = request.GET.get('tab', 'waiting')
    if tab not in REVIEW_TABS:
        tab = 'waiting'
    return render(request, 'review/list.html', _review_list_context(tab))


@review_page
@require_POST
def review_action(request, pk):
    """Every change to a story happens here, by POST, and never by GET."""
    if not _reviewer_has_access(request.user):
        if request.user.is_authenticated:
            return render(request, '403.html', {'hide_umami': True}, status=403)
        return redirect(_review_login_url(reverse('review_list')))

    story = get_object_or_404(Story, pk=pk)
    action = request.POST.get('action', '')
    tab = request.GET.get('tab', 'waiting')
    if tab not in REVIEW_TABS:
        tab = 'waiting'
    list_url = '{}?tab={}'.format(reverse('review_list'), tab)

    if action in ('save', 'publish'):
        # Edits are validated exactly like the share form validates them
        form = ReviewStoryForm(request.POST, instance=story)
        if not form.is_valid():
            # Show the same card again with the problems marked on it
            context = _review_list_context(tab)
            for item in context['stories']:
                if item.pk == story.pk:
                    item.edit_form = form
            return render(request, 'review/list.html', context)
        story = form.save(commit=False)
        if action == 'publish':
            story.approved = True
            story.rejected = False
            story.reviewed_at = timezone.now()
            story.reviewed_by = request.user
            story.save()
            messages.success(request, 'Story published. It is now on the Impact page.')
        else:
            story.save()
            messages.success(request, 'Changes saved.')
    elif action == 'reject':
        story.approved = False
        story.rejected = True
        story.reviewed_at = timezone.now()
        story.reviewed_by = request.user
        story.save(update_fields=['approved', 'rejected', 'reviewed_at', 'reviewed_by'])
        messages.success(request, 'Story marked as not published.')
    elif action == 'take_down':
        story.approved = False
        story.rejected = False
        story.save(update_fields=['approved', 'rejected'])
        messages.success(request, 'Story taken down.')
    elif action == 'waiting':
        story.rejected = False
        story.save(update_fields=['rejected'])
        messages.success(request, 'Story moved back to waiting.')
    else:
        # An unknown action changes nothing
        raise Http404
    return redirect(list_url)

def blog(request):
    category = (request.GET.get('category') or '').strip()
    valid_categories = {slug for slug, _label in Post.CATEGORY_CHOICES}
    selected_category = category if category in valid_categories else ''
    posts = Post.objects.filter(published=True)
    if selected_category:
        posts = posts.filter(category=selected_category)
    posts = posts.order_by(
        Coalesce('published_at', 'created_at').desc(),
    )
    return render(request, 'blog.html', {
        'posts': posts,
        'selected_category': selected_category,
    })

def blog_detail(request, slug):
    post = get_object_or_404(Post, slug=slug, published=True)
    return render(request, 'blog_detail.html', {'post': post})


BLOG_PUBLISH_REMINDER = (
    'Before you publish: no photos of children without parent consent, no school names '
    'or partnership details unless confirmed, and no dates or fees that are not final.'
)
BLOG_SAVE_ERROR = 'Sorry, your post could not be saved. Please try again in a moment.'
BLOG_DELETE_ERROR = 'Sorry, this post could not be deleted. Please try again in a moment.'


def _blog_owner_denial(request):
    if (
        request.user.is_authenticated
        and request.user.is_active
        and request.user.groups.filter(name='Owner').exists()
    ):
        return None
    return _deny_or_login(request)


def team_blog_image_upload(request):
    denied = _blog_owner_denial(request)
    if denied:
        return denied
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    uploaded = request.FILES.get('image')
    if not uploaded:
        return JsonResponse({'error': 'Choose an image to upload.'}, status=400)
    if uploaded.size > 4 * 1024 * 1024:
        return JsonResponse({'error': 'That file is too large. Please choose an image under 4 MB.'}, status=400)
    try:
        image = Image.open(uploaded)
        image.verify()
        uploaded.seek(0)
        image = Image.open(uploaded)
        if image.format not in {'JPEG', 'PNG', 'WEBP'}:
            raise ValueError('Unsupported image format')
        image = ImageOps.exif_transpose(image)
        has_alpha = 'A' in image.getbands() or 'transparency' in image.info
        image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
        if has_alpha:
            output = image.convert('RGBA')
            output_format, content_type = 'PNG', 'image/png'
            save_options = {'optimize': True}
        else:
            output = image.convert('RGB')
            output_format, content_type = 'JPEG', 'image/jpeg'
            save_options = {'quality': 80, 'optimize': True}
        result = io.BytesIO()
        output.save(result, format=output_format, **save_options)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return JsonResponse({'error': 'Choose a valid JPEG, PNG or WebP image.'}, status=400)
    stored = PostImage.objects.create(
        data=result.getvalue(), content_type=content_type,
        width=output.width, height=output.height,
    )
    return JsonResponse({'url': reverse('blog_image', kwargs={'pk': stored.pk})})


def blog_image(request, pk):
    image = get_object_or_404(PostImage.objects.only('data', 'content_type'), pk=pk)
    response = HttpResponse(bytes(image.data), content_type=image.content_type)
    response['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response


def _blog_editor_response(request, post, form):
    public_url = None
    if post.pk and post.published:
        public_url = reverse('blog_detail', kwargs={'slug': post.slug})
    raw_content = request.POST.get('content', '') if request.method == 'POST' else post.content
    return render(request, 'team/blog_post_form.html', {
        'page_title': 'Edit post' if post.pk else 'New post',
        'post': post,
        'form': form,
        'editor_content': clean_post_content(raw_content),
        'is_published': post.published,
        'public_url': public_url,
        'publish_reminder': BLOG_PUBLISH_REMINDER,
    })


def _record_post_event(action, post):
    record_audit_event(
        action,
        username='',
        object_type='Post',
        object_id=post.pk,
        detail={
            'post_created': 'Post created',
            'post_updated': 'Post updated',
            'post_published': 'Post published',
            'post_unpublished': 'Post unpublished',
            'post_deleted': 'Post deleted',
        }[action],
    )


@private_team_page
def team_blog_posts(request):
    denied = _blog_owner_denial(request)
    if denied:
        return denied
    filter_form = BlogPostFilterForm(request.GET or None, initial={'status': 'all'})
    status = 'all'
    if filter_form.is_valid():
        status = filter_form.cleaned_data.get('status') or 'all'
    posts = Post.objects.all().order_by('-updated_at', '-pk')
    if status == 'draft':
        posts = posts.filter(published=False)
    elif status == 'published':
        posts = posts.filter(published=True)
    return render(request, 'team/blog_posts.html', {
        'page_title': THE_MINDSET_EDIT_NAME,
        'posts': posts,
        'filter_form': filter_form,
        'selected_status': status,
    })


@private_team_page
@require_http_methods(['GET', 'POST'])
def team_blog_create(request):
    denied = _blog_owner_denial(request)
    if denied:
        return denied
    return _team_blog_edit(request, Post())


@private_team_page
@require_http_methods(['GET', 'POST'])
def team_blog_edit(request, pk):
    denied = _blog_owner_denial(request)
    if denied:
        return denied
    post = get_object_or_404(Post, pk=pk)
    return _team_blog_edit(request, post)


def _team_blog_edit(request, post):
    form = BlogPostForm(request.POST or None, instance=post)
    if request.method == 'POST':
        action = request.POST.get('action', '')
        allowed_actions = (
            {'save_published', 'unpublish'} if post.published
            else {'save_draft', 'publish'}
        )
        if action not in allowed_actions:
            form.add_error(None, 'Choose a valid post action.')
        else:
            try:
                valid = form.is_valid()
            except Error as error:
                logger.warning('Post validation failed (%s)', type(error).__name__)
                form.add_error(None, BLOG_SAVE_ERROR)
                valid = False
            if valid:
                publishing = action in {'publish', 'save_published'}
                if publishing:
                    for field, label in (
                        ('title', 'a title'),
                        ('excerpt', 'an excerpt'),
                        ('category', 'a category'),
                        ('content', 'content'),
                    ):
                        if not form.cleaned_data.get(field, '').strip():
                            form.add_error(field, 'Enter {} before publishing.'.format(label))
                if not form.errors:
                    is_new = post.pk is None
                    was_published = post.published
                    post = form.save(commit=False)
                    post.published = publishing
                    if publishing and not was_published and post.published_at is None:
                        post.published_at = timezone.now()
                    try:
                        with transaction.atomic():
                            post.save()
                            _record_post_event('post_created' if is_new else 'post_updated', post)
                            if publishing and not was_published:
                                _record_post_event('post_published', post)
                            elif not publishing and was_published:
                                _record_post_event('post_unpublished', post)
                    except Error as error:
                        logger.warning('Post save failed (%s)', type(error).__name__)
                        if is_new:
                            post.pk = None
                            post.slug = ''
                        form.add_error(None, BLOG_SAVE_ERROR)
                    else:
                        messages.success(request, 'Post saved.')
                        return redirect('team_blog_edit', pk=post.pk)
    return _blog_editor_response(request, post, form)


@private_team_page
def team_blog_preview(request, pk):
    denied = _blog_owner_denial(request)
    if denied:
        return denied
    post = get_object_or_404(Post, pk=pk)
    return render(request, 'blog_detail.html', {'post': post, 'preview': True})


@private_team_page
@require_http_methods(['GET', 'POST'])
def team_blog_delete(request, pk):
    denied = _blog_owner_denial(request)
    if denied:
        return denied
    post = get_object_or_404(Post, pk=pk)
    if request.method == 'POST' and request.POST.get('confirmed') == 'true':
        try:
            with transaction.atomic():
                _record_post_event('post_deleted', post)
                post.delete()
        except Error as error:
            logger.warning('Post delete failed (%s)', type(error).__name__)
            return render(request, 'team/blog_post_delete_confirm.html', {
                'page_title': 'Delete post',
                'post': post,
                'save_error': BLOG_DELETE_ERROR,
            })
        messages.success(request, 'Post deleted.')
        return redirect('team_blog_posts')
    return render(request, 'team/blog_post_delete_confirm.html', {
        'page_title': 'Delete post',
        'post': post,
    })

def robots_txt(request):
    """robots.txt rules, with the sitemap address for this host."""
    lines = [
        'User-agent: *',
        'Disallow: /admin/',
        'Disallow: /review/',
        'Disallow: /team/',
        'Sitemap: {}'.format(request.build_absolute_uri('/sitemap.xml')),
    ]
    return HttpResponse('\n'.join(lines) + '\n', content_type='text/plain')
