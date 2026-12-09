from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import Post
from .views import SHOP_BOOKS


class StaticViewSitemap(Sitemap):
    """The main pages of the site, each addressed by its URL name."""

    def items(self):
        pages = [
            'home',
            'about',
            'join',
            'for_schools',
            'global_opportunities',
            'innovators_circle',
            'partners',
            'privacy',
            'careers',
            'shop',
            'impact',
            'share_story',
            'contact',
        ]
        pages.extend(
            ('shop_product_detail', book['slug'])
            for book in SHOP_BOOKS
        )
        # The STEAM Experience page joins the sitemap only once it is public
        if getattr(settings, 'STEAM_EXPERIENCE_PUBLIC', False):
            pages.append('steam_experience')
            pages.append('refund_policy')
        try:
            if Post.objects.filter(published=True).exists():
                pages.append('blog')
        except Exception:
            pass
        return pages

    def location(self, item):
        if isinstance(item, tuple):
            return reverse(item[0], kwargs={'slug': item[1]})
        return reverse(item)


class PostSitemap(Sitemap):
    def items(self):
        try:
            return list(Post.objects.filter(published=True))
        except Exception:
            return []

    def location(self, item):
        return reverse('blog_detail', kwargs={'slug': item.slug})

    def lastmod(self, item):
        return item.updated_at
