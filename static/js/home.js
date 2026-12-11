(function () {
    'use strict';

    var reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var SLIDE_DELAY = 6000;
    var TOUCH_RESUME_DELAY = 5000;

    document.addEventListener('DOMContentLoaded', function () {
        initHeroSlideshow();
        initPathwayStepper();
    });

    function initHeroSlideshow() {
        var slideshow = document.querySelector('[data-hero-slideshow]');
        if (!slideshow) return;

        var slides = Array.prototype.slice.call(slideshow.querySelectorAll('.hero-slide'));
        if (!slides.length) return;

        var dots = Array.prototype.slice.call(slideshow.querySelectorAll('[data-hero-dot]'));
        var previousButton = slideshow.querySelector('[data-hero-prev]');
        var nextButton = slideshow.querySelector('[data-hero-next]');
        var index = 0;
        var timer = null;
        var paused = false;
        var touchPaused = false;
        var touchResumeTimer = null;
        var touchStartX = 0;
        var touchStartY = 0;

        slideshow.classList.add('is-enhanced');

        function show(nextIndex) {
            index = (nextIndex + slides.length) % slides.length;
            slides.forEach(function (slide, slideIndex) {
                var active = slideIndex === index;
                slide.classList.toggle('is-active', active);
                slide.setAttribute('aria-hidden', active ? 'false' : 'true');
            });
            dots.forEach(function (dot, dotIndex) {
                if (dotIndex === index) {
                    dot.setAttribute('aria-current', 'true');
                } else {
                    dot.removeAttribute('aria-current');
                }
            });
        }

        function stop() {
            if (timer) {
                window.clearTimeout(timer);
                timer = null;
            }
        }

        function start() {
            stop();
            if (reducedMotion || paused || touchPaused || document.hidden) return;
            timer = window.setTimeout(function () {
                show(index + 1);
                start();
            }, SLIDE_DELAY);
        }

        function go(nextIndex) {
            show(nextIndex);
            start();
        }

        if (previousButton) {
            previousButton.addEventListener('click', function () {
                go(index - 1);
            });
        }

        if (nextButton) {
            nextButton.addEventListener('click', function () {
                go(index + 1);
            });
        }

        dots.forEach(function (dot, dotIndex) {
            dot.addEventListener('click', function () {
                go(dotIndex);
            });
        });

        slideshow.addEventListener('keydown', function (event) {
            if (event.key === 'ArrowLeft') {
                event.preventDefault();
                go(index - 1);
            } else if (event.key === 'ArrowRight') {
                event.preventDefault();
                go(index + 1);
            }
        });

        slideshow.addEventListener('mouseenter', function () {
            paused = true;
            stop();
        });

        slideshow.addEventListener('mouseleave', function () {
            paused = false;
            start();
        });

        slideshow.addEventListener('focusin', function () {
            paused = true;
            stop();
        });

        slideshow.addEventListener('focusout', function (event) {
            if (event.relatedTarget && slideshow.contains(event.relatedTarget)) return;
            paused = false;
            start();
        });

        slideshow.addEventListener('touchstart', function (event) {
            if (touchResumeTimer) {
                window.clearTimeout(touchResumeTimer);
                touchResumeTimer = null;
            }
            touchPaused = true;
            stop();
            if (!event.touches || !event.touches.length) return;
            touchStartX = event.touches[0].clientX;
            touchStartY = event.touches[0].clientY;
        }, { passive: true });

        slideshow.addEventListener('touchend', function (event) {
            if (event.changedTouches && event.changedTouches.length) {
                var deltaX = event.changedTouches[0].clientX - touchStartX;
                var deltaY = event.changedTouches[0].clientY - touchStartY;
                if (Math.abs(deltaX) >= 45 && Math.abs(deltaX) > Math.abs(deltaY)) {
                    if (deltaX < 0) {
                        go(index + 1);
                    } else {
                        go(index - 1);
                    }
                }
            }

            touchResumeTimer = window.setTimeout(function () {
                touchPaused = false;
                touchResumeTimer = null;
                start();
            }, TOUCH_RESUME_DELAY);
        }, { passive: true });

        document.addEventListener('visibilitychange', function () {
            if (document.hidden) {
                stop();
            } else {
                start();
            }
        });

        show(0);
        start();
    }

    function initPathwayStepper() {
        var stepper = document.querySelector('[data-pathway-stepper]');
        if (!stepper) return;

        var tabs = Array.prototype.slice.call(stepper.querySelectorAll('[data-pathway-tab]'));
        var panels = Array.prototype.slice.call(stepper.querySelectorAll('[data-pathway-panel]'));
        if (!tabs.length || tabs.length !== panels.length) return;

        function select(nextIndex, moveFocus) {
            var selected = (nextIndex + tabs.length) % tabs.length;

            tabs.forEach(function (tab, tabIndex) {
                var active = tabIndex === selected;
                tab.setAttribute('aria-selected', active ? 'true' : 'false');
                tab.setAttribute('tabindex', active ? '0' : '-1');
            });

            panels.forEach(function (panel, panelIndex) {
                var active = panelIndex === selected;
                panel.hidden = !active;
                panel.classList.toggle('is-active', active);
            });

            if (moveFocus) tabs[selected].focus();
        }

        tabs.forEach(function (tab, tabIndex) {
            tab.addEventListener('click', function () {
                select(tabIndex);
            });

            tab.addEventListener('keydown', function (event) {
                var target = null;

                if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
                    target = tabIndex + 1;
                } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
                    target = tabIndex - 1;
                } else if (event.key === 'Home') {
                    target = 0;
                } else if (event.key === 'End') {
                    target = tabs.length - 1;
                }

                if (target === null) return;
                event.preventDefault();
                select(target, true);
            });
        });

        select(0);
    }
}());
