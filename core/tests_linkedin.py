from unittest import mock
import re

from django.test import SimpleTestCase

from . import views


class LinkedInLinksTests(SimpleTestCase):
    def test_footer_link_and_label_appear_on_sample_pages(self):
        for path in ('/', '/about/', '/contact/'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertContains(response, 'href="https://www.linkedin.com/company/mindsetcoders/"')
                self.assertContains(response, 'aria-label="Mindset Coders on LinkedIn"')
                self.assertContains(response, 'data-umami-event="follow-linkedin"')
                self.assertContains(response, 'data-umami-event-from="{}"'.format(
                    'home' if path == '/' else path.strip('/').replace('-', '_')
                ))

    def test_contact_has_linkedin_text_link(self):
        response = self.client.get('/contact/')
        self.assertContains(response, 'Follow Mindset Coders on LinkedIn')
        self.assertContains(response, 'target="_blank" rel="noopener noreferrer"')
        self.assertContains(response, 'data-umami-event-from="contact"')

    def test_home_hides_the_section_when_embed_list_is_empty(self):
        with mock.patch.object(views, 'LINKEDIN_POSTS', []):
            response = self.client.get('/')
        self.assertNotContains(response, 'Latest from LinkedIn')
        self.assertNotContains(response, 'linkedin-feed')

    def test_home_renders_only_the_first_three_valid_lazy_embeds(self):
        valid = [
            'https://www.linkedin.com/embed/feed/update/urn:li:activity:{}'.format(number)
            for number in (1, 2, 3, 4)
        ]
        post_links = [
            'javascript:alert(1)',
            'https://example.com/embed/feed/update/urn:li:activity:0',
            valid[0] + ' with-space',
            valid[0], valid[1], valid[2], valid[3],
        ]
        with mock.patch.object(views, 'LINKEDIN_POSTS', post_links):
            response = self.client.get('/')

        self.assertContains(response, 'Latest from LinkedIn')
        frames = re.findall(r'<iframe\b[^>]*>', response.content.decode())
        self.assertEqual(len(frames), 3)
        for frame in frames:
            self.assertIn('loading="lazy"', frame)
            self.assertIn('title="Embedded LinkedIn post"', frame)
            self.assertIn('width="100%"', frame)
            self.assertIn('height="520"', frame)
        for link in valid[:3]:
            self.assertContains(response, 'src="{}"'.format(link))
        self.assertNotContains(response, valid[3])
        self.assertNotContains(response, 'javascript:')
        self.assertNotContains(response, 'example.com')
        self.assertContains(response, 'Follow us on LinkedIn')
        self.assertContains(response, 'target="_blank" rel="noopener noreferrer"')

