(function () {
    'use strict';

    var STORAGE_KEY = 'mindset_cart';
    var MAX_QUANTITY = 10;
    var memoryCart = null;
    var storageWorks = true;
    var products = {};
    var cartUrl = '/shop/cart/';

    function cleanItems(rawItems) {
        var clean = [];
        if (!Array.isArray(rawItems)) return clean;
        rawItems.forEach(function (entry) {
            if (!entry || typeof entry !== 'object') return;
            var slug = typeof entry.slug === 'string' ? entry.slug : '';
            var quantity = parseInt(entry.quantity, 10);
            if (!slug || isNaN(quantity)) return;
            if (quantity < 1) return;
            if (quantity > MAX_QUANTITY) quantity = MAX_QUANTITY;
            var found = null;
            clean.forEach(function (item) {
                if (item.slug === slug) found = item;
            });
            if (found) {
                found.quantity = Math.min(MAX_QUANTITY, found.quantity + quantity);
            } else {
                clean.push({ slug: slug, quantity: quantity });
            }
        });
        return clean;
    }

    function readCart() {
        var raw = null;
        if (storageWorks) {
            try {
                raw = window.localStorage.getItem(STORAGE_KEY);
            } catch (error) {
                storageWorks = false;
            }
        }
        if (!storageWorks || !raw) return cleanItems(memoryCart || []);
        var parsed = null;
        try {
            parsed = JSON.parse(raw);
        } catch (error) {
            parsed = null;
        }
        if (!Array.isArray(parsed)) return cleanItems(memoryCart || []);
        memoryCart = cleanItems(parsed);
        return memoryCart.slice();
    }

    function writeCart(items) {
        memoryCart = cleanItems(items);
        if (storageWorks) {
            try {
                window.localStorage.setItem(STORAGE_KEY, JSON.stringify(memoryCart));
            } catch (error) {
                storageWorks = false;
            }
        }
    }

    function isKnown(slug) {
        return Object.prototype.hasOwnProperty.call(products, slug);
    }

    function knownItems() {
        return readCart().filter(function (item) {
            return isKnown(item.slug);
        });
    }

    function countItems() {
        var total = 0;
        knownItems().forEach(function (item) {
            total += item.quantity;
        });
        return total;
    }

    function formatUGX(value) {
        return 'UGX ' + value.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }

    function announce(message) {
        var live = document.getElementById('cart-live');
        if (live) live.textContent = message;
    }

    function element(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    function updateCartButton() {
        var button = document.getElementById('cart-button');
        if (!button) return;
        var count = countItems();
        var label = document.getElementById('cart-count');
        if (label) label.textContent = count;
        button.hidden = count === 0;
        button.setAttribute(
            'aria-label',
            count === 0 ? 'Cart, empty' : 'Cart, ' + count + (count === 1 ? ' item' : ' items')
        );
    }

    function showAddedMessage(anchor) {
        var existing = anchor.parentNode.querySelector('.cart-added');
        if (existing) existing.parentNode.removeChild(existing);
        var message = element('span', 'cart-added', 'Added to cart');
        message.setAttribute('role', 'status');
        anchor.insertAdjacentElement('afterend', message);
        window.setTimeout(function () {
            if (message.parentNode) message.parentNode.removeChild(message);
        }, 2000);
    }

    function addOne(slug) {
        if (!slug) return false;
        var items = readCart();
        var found = null;
        items.forEach(function (item) {
            if (item.slug === slug) found = item;
        });
        if (found) {
            if (found.quantity >= MAX_QUANTITY) {
                announce('You can order up to 10 of this item.');
                return false;
            }
            found.quantity += 1;
        } else {
            items.push({ slug: slug, quantity: 1 });
        }
        writeCart(items);
        var name = isKnown(slug) ? products[slug].name : 'This item';
        announce(name + ' added to cart.');
        updateCartButton();
        renderCartPage();
        renderOrderPage();
        return true;
    }

    function setQuantity(slug, quantity) {
        var items = readCart();
        var next = [];
        items.forEach(function (item) {
            if (item.slug !== slug) {
                next.push(item);
                return;
            }
            if (quantity >= 1) next.push({ slug: slug, quantity: Math.min(MAX_QUANTITY, quantity) });
        });
        writeCart(next);
        updateCartButton();
    }

    function removeItem(slug) {
        var items = readCart().filter(function (item) {
            return item.slug !== slug;
        });
        writeCart(items);
        updateCartButton();
    }

    function buildPriceLine(product) {
        var line = element('p', 'cart-line-price');
        if (product.previousPrice) {
            line.appendChild(element('del', '', formatUGX(product.previousPrice)));
        }
        line.appendChild(element('strong', '', formatUGX(product.price)));
        return line;
    }

    function buildThumb(product) {
        if (!product.image) {
            var placeholder = element('div', 'cart-line-thumb cart-line-thumb-empty', 'Photo coming soon');
            return placeholder;
        }
        var image = document.createElement('img');
        image.className = 'cart-line-thumb';
        image.src = product.image;
        image.alt = '';
        image.width = 64;
        image.height = 64;
        image.loading = 'lazy';
        return image;
    }

    function buildStepper(product, item) {
        var stepper = element('div', 'cart-stepper');
        var minus = element('button', 'cart-step', '-');
        minus.type = 'button';
        minus.setAttribute('aria-label', 'Decrease quantity of ' + product.name);
        minus.addEventListener('click', function () {
            setQuantity(product.slug, Math.max(1, item.quantity - 1));
            renderCartPage();
        });
        var value = element('span', 'cart-step-value', String(item.quantity));
        value.setAttribute('aria-live', 'polite');
        var plus = element('button', 'cart-step', '+');
        plus.type = 'button';
        plus.setAttribute('aria-label', 'Increase quantity of ' + product.name);
        plus.addEventListener('click', function () {
            setQuantity(product.slug, item.quantity + 1);
            renderCartPage();
        });
        var remove = element('button', 'cart-remove', 'Remove');
        remove.type = 'button';
        remove.setAttribute('aria-label', 'Remove ' + product.name + ' from cart');
        remove.addEventListener('click', function () {
            removeItem(product.slug);
            announce(product.name + ' removed from cart.');
            renderCartPage();
        });
        stepper.appendChild(minus);
        stepper.appendChild(value);
        stepper.appendChild(plus);
        stepper.appendChild(remove);
        return stepper;
    }

    function renderCartPage() {
        var lines = document.getElementById('cart-lines');
        if (!lines) return;
        var empty = document.getElementById('cart-empty');
        var summary = document.getElementById('cart-summary-wrap');
        var items = knownItems();
        lines.textContent = '';
        if (!items.length) {
            lines.hidden = true;
            if (empty) empty.hidden = false;
            if (summary) summary.hidden = true;
            return;
        }
        var subtotal = 0;
        items.forEach(function (item) {
            var product = products[item.slug];
            var line = element('div', 'cart-line');
            line.appendChild(buildThumb(product));
            var body = element('div', 'cart-line-body');
            var name = element('a', 'cart-line-name', product.name);
            name.href = product.url;
            body.appendChild(name);
            body.appendChild(buildPriceLine(product));
            body.appendChild(buildStepper(product, item));
            body.appendChild(element('p', 'cart-line-total', formatUGX(product.price * item.quantity)));
            line.appendChild(body);
            lines.appendChild(line);
            subtotal += product.price * item.quantity;
        });
        var subtotalEl = document.getElementById('cart-subtotal');
        if (subtotalEl) subtotalEl.textContent = formatUGX(subtotal);
        lines.hidden = false;
        if (empty) empty.hidden = true;
        if (summary) summary.hidden = false;
    }

    function renderOrderPage() {
        var summary = document.getElementById('order-summary');
        if (!summary) return;
        var holder = document.getElementById('cart-hidden-fields');
        var items = knownItems();
        var itemParam = null;
        try {
            itemParam = new URLSearchParams(window.location.search).get('item');
        } catch (error) {
            itemParam = null;
        }
        if (itemParam && isKnown(itemParam)) {
            var present = false;
            items.forEach(function (item) {
                if (item.slug === itemParam) present = true;
            });
            if (!present) {
                items.push({ slug: itemParam, quantity: 1 });
                writeCart(items);
                items = knownItems();
                updateCartButton();
            }
            try {
                var url = new URL(window.location.href);
                url.searchParams.delete('item');
                window.history.replaceState({}, '', url.pathname + url.search);
            } catch (error) {
                /* Older browsers keep the query string, and that is harmless. */
            }
        }
        if (!items.length) {
            window.location.replace(cartUrl);
            return;
        }
        var list = document.getElementById('order-summary-lines');
        if (list) list.textContent = '';
        var total = 0;
        if (holder) holder.textContent = '';
        items.forEach(function (item) {
            var product = products[item.slug];
            var lineTotal = product.price * item.quantity;
            total += lineTotal;
            if (list) {
                var line = element('li', 'order-summary-line');
                var text = element('span', 'order-summary-line-text',
                    product.name + ' x ' + item.quantity);
                line.appendChild(text);
                line.appendChild(element('span', 'order-summary-line-total', formatUGX(lineTotal)));
                list.appendChild(line);
            }
            if (holder) {
                var input = document.createElement('input');
                input.type = 'hidden';
                input.name = 'quantity_' + item.slug;
                input.value = String(item.quantity);
                holder.appendChild(input);
            }
        });
        var totalEl = document.getElementById('order-total');
        if (totalEl) totalEl.textContent = formatUGX(total);
        summary.hidden = false;
    }

    function readProductData() {
        var nodes = document.querySelectorAll('[data-cart-product]');
        for (var i = 0; i < nodes.length; i += 1) {
            var node = nodes[i];
            var slug = node.getAttribute('data-slug');
            if (!slug) continue;
            products[slug] = {
                slug: slug,
                name: node.getAttribute('data-name') || '',
                price: parseInt(node.getAttribute('data-price'), 10) || 0,
                previousPrice: parseInt(node.getAttribute('data-previous-price'), 10) || 0,
                url: node.getAttribute('data-url') || '',
                image: node.getAttribute('data-image') || ''
            };
        }
        var data = document.getElementById('cart-data');
        if (data && data.getAttribute('data-cart-page')) {
            cartUrl = data.getAttribute('data-cart-page');
        }
    }

    function bindAddButtons() {
        document.addEventListener('click', function (event) {
            var anchor = event.target.closest ? event.target.closest('[data-add-to-cart]') : null;
            if (!anchor) return;
            event.preventDefault();
            if (addOne(anchor.getAttribute('data-add-to-cart'))) showAddedMessage(anchor);
        });
    }

    function start() {
        readProductData();
        bindAddButtons();
        renderCartPage();
        renderOrderPage();
        updateCartButton();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }
}());
