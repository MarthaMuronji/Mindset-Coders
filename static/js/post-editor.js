(function () {
    'use strict';

    var input = document.getElementById('id_content');
    var editor = document.getElementById('post-editor');
    var toolbar = document.getElementById('post-editor-toolbar');
    var form = input && (input.form || input.closest('form'));
    if (!window.Quill || !input || !editor || !toolbar) {
        return;
    }

    var Parchment = Quill.import('parchment');
    var Delta = Quill.import('delta');
    var PostColour = new Parchment.ClassAttributor('color', 'post', {
        scope: Parchment.Scope.INLINE,
        whitelist: ['navy', 'green', 'highlight']
    });
    Quill.register({ 'formats/color': PostColour }, true);

    var quill = new Quill(editor, {
        theme: 'snow',
        formats: ['bold', 'italic', 'header', 'list', 'blockquote', 'link', 'image', 'color'],
        modules: {
            toolbar: {
                container: toolbar,
                handlers: {
                    image: function () { chooseImage(); },
                    'post-navy': function () { toggleColour('navy'); },
                    'post-green': function () { toggleColour('green'); },
                    'post-highlight': function () { toggleColour('highlight'); }
                }
            }
        }
    });

    function toggleColour(value) {
        var current = quill.getFormat().color;
        quill.format('color', current === value ? false : value, 'user');
    }

    function chooseImage() {
        var picker = document.createElement('input');
        var selection = quill.getSelection(true);
        picker.type = 'file';
        picker.accept = 'image/jpeg,image/png,image/webp';
        picker.addEventListener('change', function () {
            var file = picker.files && picker.files[0];
            if (!file) return;
            var alt = window.prompt('Add alt text for this image. Leave it empty if you prefer.');
            if (alt === null) return;
            var body = new FormData();
            body.append('image', file);
            fetch(form.getAttribute('data-image-upload-url'), {
                method: 'POST',
                body: body,
                headers: {'X-CSRFToken': getCookie('csrftoken')},
                credentials: 'same-origin'
            }).then(function (response) {
                return response.json().then(function (data) {
                    if (!response.ok) throw new Error(data.error || 'The image could not be uploaded.');
                    return data;
                });
            }).then(function (data) {
                var index = selection ? selection.index : quill.getLength() - 1;
                quill.insertEmbed(index, 'image', data.url, 'user');
                quill.setSelection(index + 1, 0, 'silent');
                var inserted = quill.root.querySelector('img[src="' + data.url + '"]');
                if (inserted) inserted.setAttribute('alt', alt);
                syncContent();
            }).catch(function (error) {
                window.alert(error.message);
            });
        });
        picker.click();
    }

    function getCookie(name) {
        var prefix = name + '=';
        var cookies = document.cookie.split(';');
        for (var i = 0; i < cookies.length; i += 1) {
            var cookie = cookies[i].trim();
            if (cookie.indexOf(prefix) === 0) return decodeURIComponent(cookie.slice(prefix.length));
        }
        return '';
    }

    function colourMatcher(value) {
        return function (node, delta) {
            return delta.compose(new Delta().retain(delta.length(), { color: value }));
        };
    }

    if (quill.clipboard) {
        quill.clipboard.addMatcher('img', function (node, delta) {
            var source = node.getAttribute('src') || '';
            return /^\/the-mindset-edit\/images\/[0-9]+\/$/.test(source) ? delta : new Delta();
        });
        quill.clipboard.addMatcher('span.post-navy', colourMatcher('navy'));
        quill.clipboard.addMatcher('span.post-green', colourMatcher('green'));
        quill.clipboard.addMatcher('span.post-highlight', colourMatcher('highlight'));
    }

    editor.addEventListener('drop', function (event) {
        var data = event.dataTransfer;
        if (!data) {
            return;
        }
        var hasFiles = data.files && data.files.length > 0;
        var html = data.getData ? data.getData('text/html') : '';
        if (hasFiles || /<img/i.test(html || '')) {
            event.preventDefault();
        }
    });

    function syncContent() {
        input.value = quill.root.innerHTML;
    }

    quill.on('text-change', syncContent);
    if (form) {
        form.addEventListener('submit', syncContent);
    }

    if (input.value) {
        var scratch = document.createElement('div');
        scratch.innerHTML = input.value;
        var imageAlts = Array.prototype.map.call(scratch.querySelectorAll('img'), function (node) {
            return node.getAttribute('alt') || '';
        });
        quill.clipboard.dangerouslyPasteHTML(input.value, 'api');
        Array.prototype.forEach.call(quill.root.querySelectorAll('img'), function (node, index) {
            node.setAttribute('alt', imageAlts[index] || '');
        });
    }
    syncContent();
})();
