(function () {
    'use strict';

    var input = document.getElementById('id_content');
    var editor = document.getElementById('post-editor');
    var toolbar = document.getElementById('post-editor-toolbar');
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
        formats: ['bold', 'italic', 'header', 'list', 'blockquote', 'link', 'color'],
        modules: {
            toolbar: {
                container: toolbar,
                handlers: {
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

    function colourMatcher(value) {
        return function (node, delta) {
            return delta.compose(new Delta().retain(delta.length(), { color: value }));
        };
    }

    if (quill.clipboard) {
        quill.clipboard.addMatcher('img', function () {
            return new Delta();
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
        input.value = typeof quill.getSemanticHTML === 'function'
            ? quill.getSemanticHTML()
            : quill.root.innerHTML;
    }

    quill.on('text-change', syncContent);
    var form = input.form || input.closest('form');
    if (form) {
        form.addEventListener('submit', syncContent);
    }

    if (input.value) {
        quill.clipboard.dangerouslyPasteHTML(input.value, 'api');
    }
    syncContent();
})();
