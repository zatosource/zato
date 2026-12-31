
// ////////////////////////////////////////////////////////////////////////

(function($) {

    $.namespace('zato.ui_helpers');

    var _labels = {
        copiedToClipboard: 'Copied to clipboard'
    };

    var _config = {

        // Which side of the element a flash appears on when the caller names none
        flashPlacement: 'top',

        // The compact look of a flash, and its distance from the element, in pixels
        flashTheme: 'flash',
        flashOffset: [0, 6],

        // Above jQuery UI dialogs, so that a flash for a button in a dialog is not covered by it
        flashZIndex: 100001
    };

// ////////////////////////////////////////////////////////////////////////

    $.fn.zato.ui_helpers.esc_html = function(text) {

        // Escape ampersands first ..
        var out = text.replace(/&/g, '&amp;');

        // .. then angle brackets ..
        out = out.replace(/</g, '&lt;');
        out = out.replace(/>/g, '&gt;');

        // .. and finally both kinds of quotes.
        out = out.replace(/"/g, '&quot;');
        out = out.replace(/'/g, '&#39;');

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    function _dismissTooltip(tip) {
        tip.hide();
        tip.destroy();
    }

// ////////////////////////////////////////////////////////////////////////

    $.fn.zato.ui_helpers.flash_tooltip = function(element, message, placement) {

        if (placement === undefined) {
            placement = _config.flashPlacement;
        }

        // An element whose text wraps has one box per line, and the text ends in the last one
        var boxes = element.getClientRects();
        var box = boxes.length === 0 ? element.getBoundingClientRect() : boxes[boxes.length - 1];

        var tip = tippy(element, {
            content: message,
            trigger: 'manual',
            theme: _config.flashTheme,
            arrow: false,
            offset: _config.flashOffset,
            getReferenceClientRect: function() {
                return box;
            },
            placement: placement,
            zIndex: _config.flashZIndex,
            duration: [100, 100],
            onShown: function(instance) {
                setTimeout(function() { _dismissTooltip(instance); }, 600);
            }
        });
        tip.show();
    };

// ////////////////////////////////////////////////////////////////////////

    $.fn.zato.ui_helpers.copy_to_clipboard = function(element, text, placement) {
        navigator.clipboard.writeText(text).then(function() {
            $.fn.zato.ui_helpers.flash_tooltip(element, _labels.copiedToClipboard, placement);
        });
    };

// ////////////////////////////////////////////////////////////////////////

})(jQuery);
