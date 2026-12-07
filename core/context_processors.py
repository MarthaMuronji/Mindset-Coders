from django.conf import settings

from . import views
from .models import Post
from .views import get_current_stage

# Pages that must never carry the STEAM Experience promotion: the
# experience page itself, both ways of contacting the team, the privacy
# page, the story form, and the whole private review area (every url
# name that starts with "review"). The admin is checked separately
# because its url names are unrelated to the public site.
EXCLUDED_URL_NAMES = frozenset({
    'steam_experience',
    'contact',
    'privacy',
    'share_story',
})


def steam_promo(request):
    """Tell templates whether the corner chip may appear on this page.

    The Home view already passes steam_public for the announcement strip
    and the pop up, so this only adds the shared chip variables. The
    start date is the one fact the countdown wording is built from.
    """
    stage_info = views.get_current_stage()
    show = settings.STEAM_EXPERIENCE_PUBLIC and not stage_info['is_ended']
    if show:
        match = getattr(request, 'resolver_match', None)
        if match is None or match.namespace == 'admin':
            show = False
        else:
            name = match.url_name or ''
            if name in EXCLUDED_URL_NAMES or name.startswith('review'):
                show = False
    return {
        'steam_promo': show,
        'steam_start_date': '2026-11-23',
        'steam_stage': stage_info,
        'current_stage_line': stage_info['line'],
        'linkedin_url': views.LINKEDIN_URL,
        'linkedin_posts': [
            link for link in views.LINKEDIN_POSTS
            if isinstance(link, str)
            and link.startswith('https://www.linkedin.com/embed/feed/update/urn:li:')
            and not any(character.isspace() for character in link)
        ][:3],
    }


def blog_available(request):
    """Show the footer link only when published posts can be queried.

    The shared blog wording and category list travel with the same check so
    every page that mentions The Mindset Edit uses the same words.
    """
    try:
        has_published_posts = Post.objects.filter(published=True).exists()
    except Exception:
        has_published_posts = False
    return {
        'blog_available': has_published_posts,
        'mindset_edit_name': views.THE_MINDSET_EDIT_NAME,
        'mindset_edit_tagline': views.THE_MINDSET_EDIT_TAGLINE,
        'mindset_edit_intro': views.THE_MINDSET_EDIT_INTRO,
        'mindset_edit_empty_state': views.THE_MINDSET_EDIT_EMPTY_STATE,
        'blog_categories': views.BLOG_CATEGORIES,
    }
