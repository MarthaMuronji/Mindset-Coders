(function () {
    'use strict';

    const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const supportsIntersectionObserver = typeof window.IntersectionObserver === 'function';
    const root = document.documentElement;
    let revealObserver = null;

    function revealElement(el) {
        el.classList.add('is-visible');
        if (revealObserver) revealObserver.unobserve(el);
    }

    function revealEverything() {
        root.classList.remove('reveal-active');
        document.querySelectorAll('.reveal').forEach(revealElement);
    }

    window.addEventListener('error', revealEverything);
    window.addEventListener('unhandledrejection', revealEverything);

    if (!prefersReducedMotion && supportsIntersectionObserver) {
        root.classList.add('reveal-active');
    }

    document.addEventListener('DOMContentLoaded', function () {
    const siteHeader = document.querySelector('.site-header');
    if (siteHeader) {
        let headerTicking = false;
        const updateHeader = function () {
            siteHeader.classList.toggle('is-scrolled', window.scrollY > 8);
            headerTicking = false;
        };
        updateHeader();
        window.addEventListener('scroll', function () {
            if (!headerTicking) {
                window.requestAnimationFrame(updateHeader);
                headerTicking = true;
            }
        }, { passive: true });
    }

    const navToggle = document.querySelector('.nav-toggle');
    const navCollapse = document.querySelector('.nav-collapse');
    const setMenuOpen = function (open) {
        if (!navCollapse) return;
        navCollapse.classList.toggle('open', open);
        if (navToggle) navToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    };

    if (navToggle && navCollapse) {
        navToggle.addEventListener('click', function () {
            setMenuOpen(!navCollapse.classList.contains('open'));
        });

        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape' && navCollapse.classList.contains('open')) {
                setMenuOpen(false);
                navToggle.focus();
            }
        });
    }

    if (navCollapse) {
        navCollapse.querySelectorAll('a').forEach(function (link) {
            link.addEventListener('click', function () {
                setMenuOpen(false);
            });
        });
    }

    const revealEls = document.querySelectorAll('.reveal');

    if (prefersReducedMotion) {
        revealEls.forEach(revealElement);
    } else if (!supportsIntersectionObserver) {
        revealEls.forEach(revealElement);
    } else {
        try {
            revealObserver = new IntersectionObserver(function (entries) {
                entries.forEach(function (entry) {
                    if (entry.isIntersecting) revealElement(entry.target);
                });
            }, { threshold: 0, rootMargin: '0px 0px -40px 0px' });

            revealEls.forEach(function (el) {
                revealObserver.observe(el);
            });

            function revealHashTarget(hash) {
                if (!hash || hash === '#') return;
                let target;
                try {
                    target = document.getElementById(decodeURIComponent(hash.slice(1)));
                } catch (error) {
                    return;
                }
                if (!target) return;

                let ancestor = target;
                while (ancestor && ancestor !== document.body) {
                    if (ancestor.matches('.reveal')) revealElement(ancestor);
                    ancestor = ancestor.parentElement;
                }
                target.querySelectorAll('.reveal').forEach(revealElement);
            }

            function handleAnchorClick(event) {
                const anchor = event.target.closest && event.target.closest('a[href]');
                if (!anchor) return;
                const url = new URL(anchor.href, window.location.href);
                if (
                    url.origin === window.location.origin &&
                    url.pathname === window.location.pathname &&
                    url.search === window.location.search
                ) {
                    revealHashTarget(url.hash);
                }
            }

            document.addEventListener('click', handleAnchorClick, true);
            window.addEventListener('hashchange', function () {
                revealHashTarget(window.location.hash);
            });
            revealHashTarget(window.location.hash);

            function revealVisibleElementsAfterLoad() {
                window.setTimeout(function () {
                    revealEls.forEach(function (el) {
                        if (el.classList.contains('is-visible')) return;
                        const rect = el.getBoundingClientRect();
                        if (
                            rect.bottom > 0 && rect.top < window.innerHeight &&
                            rect.right > 0 && rect.left < window.innerWidth
                        ) {
                            revealElement(el);
                        }
                    });
                }, 1500);
            }

            if (document.readyState === 'complete') {
                revealVisibleElementsAfterLoad();
            } else {
                window.addEventListener('load', revealVisibleElementsAfterLoad, { once: true });
            }
        } catch (error) {
            revealEverything();
        }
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
            el.textContent = '0' + (el.dataset.suffix || '');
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

    });
}());
