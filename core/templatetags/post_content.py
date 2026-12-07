"""Cleaning and rendering for The Mindset Edit post bodies.

The cleaned HTML is the only post markup that may reach a page. The same
function runs when the editor saves and when a post is rendered, and the
template filter is the single place where the result is marked safe.
"""
import re

import nh3
from django import template
from django.utils.safestring import mark_safe

register = template.Library()

ALLOWED_TAGS = frozenset({
    'p', 'br', 'strong', 'em', 'h2', 'h3', 'ul', 'ol', 'li',
    'blockquote', 'a', 'span',
})
ALLOWED_CLASSES = frozenset({'post-navy', 'post-green', 'post-highlight'})
BLOCK_TAG_PATTERN = re.compile(r'<(?:p|h2|h3|ul|ol|blockquote)(?:\s|>)', re.IGNORECASE)


def _paragraphs(value):
    """Turn cleaned plain text or inline markup into paragraphs."""
    blocks = re.split(r'(?:\r?\n){2,}', value)
    paragraphs = []
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if lines:
            paragraphs.append('<p>{}</p>'.format('<br>'.join(lines)))
    return ''.join(paragraphs)


def clean_post_content(value):
    """Return post HTML with only the approved tags, attributes and classes."""
    if not value:
        return ''
    cleaned = nh3.clean(
        str(value),
        tags=set(ALLOWED_TAGS),
        clean_content_tags={'script', 'style'},
        attributes={'a': {'href'}},
        allowed_classes={'span': set(ALLOWED_CLASSES)},
        link_rel='noopener noreferrer',
        set_tag_attribute_values={'a': {'target': '_blank'}},
        url_schemes={'http', 'https', 'mailto'},
        url_relative='deny',
    ).strip()
    if not cleaned:
        return ''
    # Legacy posts were saved as plain text with no block tags. Keep their
    # paragraphs and line breaks instead of rendering one long line.
    if not BLOCK_TAG_PATTERN.search(cleaned):
        cleaned = _paragraphs(cleaned)
    if not re.sub(r'<[^>]+>', '', cleaned).replace('&nbsp;', ' ').strip():
        return ''
    return cleaned


@register.filter(name='post_content')
def post_content(value):
    """Safely render a post body after cleaning it."""
    return mark_safe(clean_post_content(value))
