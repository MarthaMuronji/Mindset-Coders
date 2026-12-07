import re
from unittest import mock

from django.test import SimpleTestCase

from . import views


class ForSchoolsHeroSlideshowTests(SimpleTestCase):
    def test_for_schools_renders_with_valid_photos_and_defers_later_images(self):
        response = self.client.get('/for-schools/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-hero-slideshow')
        self.assertContains(response, 'aria-roledescription="carousel"')
        self.assertContains(response, 'aria-label="For Schools slideshow"')
        self.assertContains(response, 'data-autoplay="true"')
        self.assertContains(response, 'data-interval="6000"')
        self.assertContains(response, 'data-page="for-schools"')
        self.assertContains(response, 'aria-label="Previous slide"')
        self.assertContains(response, 'aria-label="Next slide"')
        self.assertContains(response, 'aria-label="Pause slideshow"')
        self.assertContains(response, 'data-slideshow-controls hidden')

        html = response.content.decode()
        slide_markup = re.findall(
            r'<div class="hero-slideshow__slide[^>]*>[\s\S]*?</div>',
            html,
        )
        school_images = [re.search(r'<img\b[^>]*>', slide).group(0) for slide in slide_markup]
        self.assertEqual(len(school_images), 3)
        first, second, third = school_images
        self.assertIn('src="/static/images/schools.jpg"', first)
        self.assertIn('alt="Pupils in green and white school uniforms gathered around a small robot with a solar panel in a computer room"', first)
        self.assertNotRegex(first, r'data-src=')
        self.assertIn('data-src="/static/images/schools-how.jpg"', second)
        self.assertIn('alt="Two schoolgirls building a wooden robot with a solar panel"', second)
        self.assertNotRegex(second, r'(?<!data-)src=')
        self.assertIn('data-src="/static/images/schools-programs.jpg"', third)
        self.assertIn('alt="Pupils in school uniform wiring small electronic components"', third)
        self.assertNotRegex(third, r'(?<!data-)src=')
        
        for tag in school_images:
            self.assertIn('width="900"', tag)
            self.assertIn('height="600"', tag)

    def test_empty_alt_and_missing_image_are_skipped(self):
        config = {
            'photos': [
                {'src': 'images/schools.jpg', 'alt': ''},
                {'src': 'images/not-here.jpg', 'alt': 'Unprovided alt text'},
                {'src': 'images/schools-how.jpg', 'alt': 'Two schoolgirls building a wooden robot with a solar panel'},
            ],
            'video_id': '',
            'video_poster': '',
            'video_title': '',
        }
        with mock.patch.object(views, 'HERO_SLIDES', {'for_schools': config}):
            response = self.client.get('/for-schools/')
        self.assertContains(response, 'src="/static/images/schools-how.jpg"')
        self.assertNotContains(response, 'images/schools.jpg')
        self.assertNotContains(response, 'images/not-here.jpg')
        self.assertContains(response, 'Two schoolgirls building a wooden robot with a solar panel')

    def test_no_valid_photos_falls_back_to_the_existing_hero(self):
        config = {
            'photos': [{'src': 'images/missing.jpg', 'alt': 'Not used'}],
            'video_id': 'Abcdefgh_1-',
            'video_poster': 'images/schools-how.jpg',
            'video_title': 'A video title',
        }
        with mock.patch.object(views, 'HERO_SLIDES', {'for_schools': config}):
            response = self.client.get('/for-schools/')
        self.assertContains(response, '<section class="about-hero reveal">')
        self.assertContains(response, 'Bring STEAM to your school')
        self.assertNotContains(response, 'data-hero-slideshow')
        self.assertNotContains(response, 'A video title')

    def test_video_uses_a_still_poster_until_play_and_has_no_initial_iframe(self):
        config = {
            'photos': [{'src': 'images/schools-how.jpg', 'alt': 'Two schoolgirls building a wooden robot with a solar panel'}],
            'video_id': 'Abcdefgh_1-',
            'video_poster': 'images/schools-programs.jpg',
            'video_title': 'An accessible video title',
        }
        with mock.patch.object(views, 'HERO_SLIDES', {'for_schools': config}):
            response = self.client.get('/for-schools/')
        self.assertContains(response, 'data-video-id="Abcdefgh_1-"')
        self.assertContains(response, 'data-video-title="An accessible video title"')
        self.assertContains(response, 'data-src="/static/images/schools-programs.jpg"')
        self.assertContains(response, 'aria-label="An accessible video title"')
        self.assertContains(response, 'data-umami-event="hero-video-play"')
        self.assertContains(response, 'data-umami-event-from="for-schools"')
        self.assertNotContains(response, 'youtube-nocookie.com/embed')
        self.assertNotContains(response, '<iframe')

    def test_invalid_video_id_does_not_add_a_video_slide(self):
        config = {
            'photos': [{'src': 'images/schools-how.jpg', 'alt': 'Two schoolgirls building a wooden robot with a solar panel'}],
            'video_id': 'contains space',
            'video_poster': 'images/schools-programs.jpg',
            'video_title': 'An accessible video title',
        }
        with mock.patch.object(views, 'HERO_SLIDES', {'for_schools': config}):
            response = self.client.get('/for-schools/')
        self.assertNotContains(response, 'data-video-id')
        self.assertNotContains(response, 'An accessible video title')
        self.assertNotContains(response, '<iframe')

    def test_only_five_valid_photo_slides_are_used(self):
        config = {
            'photos': [
                {'src': 'images/schools-how.jpg', 'alt': 'Two schoolgirls building a wooden robot with a solar panel'}
                for _ in range(7)
            ],
            'video_id': '',
            'video_poster': '',
            'video_title': '',
        }
        with mock.patch.object(views, 'HERO_SLIDES', {'for_schools': config}):
            response = self.client.get('/for-schools/')
        self.assertEqual(len(re.findall(r'\bdata-hero-slide(?:\s|>)', response.content.decode())), 5)

    def test_other_pages_do_not_receive_a_slideshow(self):
        response = self.client.get('/about/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'data-hero-slideshow')
