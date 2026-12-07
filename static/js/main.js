document.addEventListener('DOMContentLoaded', function () {
    const navCollapse = document.querySelector('.nav-collapse');
    if (navCollapse) {
        navCollapse.querySelectorAll('a').forEach(function (link) {
            link.addEventListener('click', function () {
                navCollapse.classList.remove('open');
            });
        });
    }

    const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const revealEls = document.querySelectorAll('.reveal');

    if (prefersReducedMotion) {
        revealEls.forEach(function (el) {
            el.classList.add('is-visible');
        });
    } else {
        const revealObserver = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (entry.isIntersecting) {
                    entry.target.classList.add('is-visible');
                    revealObserver.unobserve(entry.target);
                }
            });
        }, { threshold: 0.15 });

        revealEls.forEach(function (el) {
            revealObserver.observe(el);
        });
    }

    const counters = document.querySelectorAll('.stat-number[data-count]');

    function setFinalCount(el) {
        const target = parseInt(el.dataset.count, 10);
        const suffix = el.dataset.suffix || '';
        el.textContent = target.toLocaleString() + suffix;
    }

    if (prefersReducedMotion) {
        counters.forEach(setFinalCount);
    } else {
        const countObserver = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (entry.isIntersecting) {
                    animateCount(entry.target);
                    countObserver.unobserve(entry.target);
                }
            });
        }, { threshold: 0.5 });

        counters.forEach(function (el) {
            countObserver.observe(el);
        });
    }

    function animateCount(el) {
        const target = parseInt(el.dataset.count, 10);
        const suffix = el.dataset.suffix || '';
        const duration = 1200;
        const start = performance.now();

        function step(now) {
            const progress = Math.min((now - start) / duration, 1);
            const eased = 1 - Math.pow(1 - progress, 3);
            const current = Math.floor(eased * target);
            el.textContent = current.toLocaleString() + suffix;
            if (progress < 1) {
                requestAnimationFrame(step);
            } else {
                el.textContent = target.toLocaleString() + suffix;
            }
        }
        requestAnimationFrame(step);
    }

    document.querySelectorAll('[data-hero-slideshow]').forEach(function (slideshow) {
        const slides = Array.from(slideshow.querySelectorAll('[data-hero-slide]'));
        const controls = slideshow.querySelector('[data-slideshow-controls]');
        const dotsContainer = slideshow.querySelector('[data-slide-dots]');
        const previousButton = slideshow.querySelector('[data-slide-previous]');
        const nextButton = slideshow.querySelector('[data-slide-next]');
        const toggleButton = slideshow.querySelector('[data-slide-toggle]');
        if (!slides.length || !controls || !dotsContainer || !previousButton || !nextButton || !toggleButton) return;

        const connection = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
        const saveData = Boolean(connection && connection.saveData);
        const canAutoplay = slideshow.dataset.autoplay === 'true' && !prefersReducedMotion && !saveData;
        const interval = Math.max(parseInt(slideshow.dataset.interval, 10) || 6000, 1000);
        const dots = [];
        let windowHasLoaded = document.readyState === 'complete';
        let currentIndex = Math.max(slides.findIndex(function (slide) {
            return slide.classList.contains('is-active');
        }), 0);
        let timer = null;
        let pointerInside = false;
        let focusInside = false;
        let touching = false;
        let userPaused = false;
        let videoPlayed = false;

        function loadSlideImage(slide) {
            if (!windowHasLoaded && !saveData) return;
            const image = slide.querySelector('img[data-src]');
            if (!image) return;
            image.src = image.dataset.src;
            image.removeAttribute('data-src');
            image.loading = 'eager';
        }

        function clearTimer() {
            if (timer !== null) {
                window.clearInterval(timer);
                timer = null;
            }
        }

        function updateToggleButton() {
            const paused = userPaused || !canAutoplay || videoPlayed;
            toggleButton.setAttribute('aria-label', paused ? 'Play slideshow' : 'Pause slideshow');
            toggleButton.querySelector('span').textContent = paused ? '▶' : 'Ⅱ';
            toggleButton.disabled = videoPlayed || !canAutoplay;
        }

        function shouldAutoplay() {
            return canAutoplay && !userPaused && !videoPlayed && !pointerInside && !focusInside && !touching;
        }

        function startTimer() {
            clearTimer();
            if (slides.length > 1 && shouldAutoplay()) {
                timer = window.setInterval(function () {
                    showSlide(currentIndex + 1);
                }, interval);
            }
        }

        function showSlide(index) {
            currentIndex = (index + slides.length) % slides.length;
            slides.forEach(function (slide, slideIndex) {
                const isCurrent = slideIndex === currentIndex;
                slide.classList.toggle('is-active', isCurrent);
                slide.setAttribute('aria-hidden', isCurrent ? 'false' : 'true');
                if (isCurrent) loadSlideImage(slide);
            });
            dots.forEach(function (dot, dotIndex) {
                if (dotIndex === currentIndex) dot.setAttribute('aria-current', 'true');
                else dot.removeAttribute('aria-current');
            });
        }

        slides.forEach(function (_slide, index) {
            const dot = document.createElement('button');
            dot.className = 'hero-slideshow__dot';
            dot.type = 'button';
            dot.setAttribute('aria-label', 'Go to slide ' + (index + 1));
            dot.addEventListener('click', function () {
                showSlide(index);
                startTimer();
            });
            dotsContainer.appendChild(dot);
            dots.push(dot);
        });

        previousButton.addEventListener('click', function () {
            showSlide(currentIndex - 1);
            startTimer();
        });
        nextButton.addEventListener('click', function () {
            showSlide(currentIndex + 1);
            startTimer();
        });
        toggleButton.addEventListener('click', function () {
            if (!canAutoplay || videoPlayed) return;
            userPaused = !userPaused;
            updateToggleButton();
            startTimer();
        });

        slideshow.addEventListener('keydown', function (event) {
            if (event.key === 'ArrowLeft') {
                event.preventDefault();
                showSlide(currentIndex - 1);
                startTimer();
            } else if (event.key === 'ArrowRight') {
                event.preventDefault();
                showSlide(currentIndex + 1);
                startTimer();
            }
        });
        slideshow.addEventListener('pointerenter', function () {
            pointerInside = true;
            clearTimer();
        });
        slideshow.addEventListener('pointerleave', function () {
            pointerInside = false;
            startTimer();
        });
        slideshow.addEventListener('focusin', function () {
            focusInside = true;
            clearTimer();
        });
        slideshow.addEventListener('focusout', function (event) {
            if (!slideshow.contains(event.relatedTarget)) {
                focusInside = false;
                startTimer();
            }
        });
        slideshow.addEventListener('touchstart', function () {
            touching = true;
            clearTimer();
        }, {passive: true});
        ['touchend', 'touchcancel'].forEach(function (eventName) {
            slideshow.addEventListener(eventName, function () {
                touching = false;
                startTimer();
            }, {passive: true});
        });

        slideshow.querySelectorAll('[data-hero-video-play]').forEach(function (playButton) {
            playButton.addEventListener('click', function () {
                const videoSlide = playButton.closest('[data-video-id]');
                const videoFrame = videoSlide && videoSlide.querySelector('[data-video-frame]');
                if (!videoSlide || !videoFrame) return;
                videoPlayed = true;
                userPaused = true;
                clearTimer();
                updateToggleButton();
                const iframe = document.createElement('iframe');
                iframe.src = 'https://www.youtube-nocookie.com/embed/' + videoSlide.dataset.videoId + '?autoplay=1&rel=0';
                iframe.title = videoSlide.dataset.videoTitle;
                iframe.allow = 'autoplay; encrypted-media; fullscreen';
                iframe.allowFullscreen = true;
                iframe.loading = 'lazy';
                videoFrame.replaceChildren(iframe);
            });
        });

        slideshow.classList.add('is-enhanced');
        slides.forEach(function (slide, index) {
            if (index === currentIndex) loadSlideImage(slide);
        });
        controls.hidden = false;
        updateToggleButton();

        function afterWindowLoad() {
            windowHasLoaded = true;
            if (!saveData) {
                slides.forEach(function (slide) {
                    loadSlideImage(slide);
                });
            }
            startTimer();
        }

        if (document.readyState === 'complete') afterWindowLoad();
        else window.addEventListener('load', afterWindowLoad, {once: true});
    });

});
