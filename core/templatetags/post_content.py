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
INTERNAL_IMAGE_SRC = re.compile(r'^/the-mindset-edit/images/[0-9]+/$')
SAFE_IMAGE_PREFIX = 'https://mindset-image.invalid'
IMAGE_TAG_PATTERN = re.compile(r'<img\b[^>]*>', re.IGNORECASE)
IMAGE_SRC_PATTERN = re.compile(r'\bsrc\s*=\s*(["\'])(.*?)\1', re.IGNORECASE)
CLEANED_IMAGE_SRC_PATTERN = re.compile(r'(?:^|\s)src\s*=\s*(["\'])(.*?)\1', re.IGNORECASE)


def _remove_untrusted_images(value):
    def keep_internal_image(match):
        source = IMAGE_SRC_PATTERN.search(match.group(0))
        if not source or not INTERNAL_IMAGE_SRC.fullmatch(source.group(2)):
            return ''
        return match.group(0).replace(source.group(2), SAFE_IMAGE_PREFIX + source.group(2), 1)

    return IMAGE_TAG_PATTERN.sub(keep_internal_image, value)


def _remove_images_with_untrusted_cleaned_src(value):
    def keep_internal_image(match):
        source = CLEANED_IMAGE_SRC_PATTERN.search(match.group(0))
        if not source or not INTERNAL_IMAGE_SRC.fullmatch(source.group(2)):
            return ''
        return match.group(0)

    return IMAGE_TAG_PATTERN.sub(keep_internal_image, value)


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
    value = _remove_untrusted_images(str(value))
    cleaned = nh3.clean(
        value,
        tags=set(ALLOWED_TAGS) | {'img'},
        clean_content_tags={'script', 'style'},
        attributes={'a': {'href'}, 'img': {'src', 'alt'}},
        allowed_classes={'span': set(ALLOWED_CLASSES)},
        link_rel='noopener noreferrer',
        set_tag_attribute_values={'a': {'target': '_blank'}},
        url_schemes={'http', 'https', 'mailto'},
        url_relative='deny',
    ).strip()
    cleaned = cleaned.replace(SAFE_IMAGE_PREFIX, '')
    cleaned = _remove_images_with_untrusted_cleaned_src(cleaned)
    if not cleaned:
        return ''
    # Legacy posts were saved as plain text with no block tags. Keep their
    # paragraphs and line breaks instead of rendering one long line.
    if not BLOCK_TAG_PATTERN.search(cleaned):
        cleaned = _paragraphs(cleaned)
    if not re.sub(r'<[^>]+>', '', cleaned).replace('&nbsp;', ' ').strip() and '<img ' not in cleaned:
        return ''
    return cleaned


@register.filter(name='post_content')
def post_content(value):
    """Safely render a post body after cleaning it."""
    return mark_safe(clean_post_content(value))
