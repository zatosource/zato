/*
 * action-runner.js
 *
 * Reusable "click a link, POST something, show OK or error inline" component.
 * Shows a tippy tooltip on the clicked link with a green check or red x,
 * plus a "Show details" link on error that opens the existing .invoker-modal-* overlay.
 *
 * Public API:
 *
 *   $.fn.zato.action_runner.run({
 *       link_elem: <anchor element>,
 *       url: '<POST target>',
 *       data: '<optional POST body>',
 *       parse: function(jqXHR, textStatus) {
 *           return {is_success, label, details_title, details_body, details_lexer, status_code};
 *       },
 *       details_modal_title: 'Response',
 *       placement: 'left',
 *       show_spinner: true,
 *       on_success: function(instance, r) { ... },
 *       on_error: function(instance, r) { ... }
 *   });
 *
 *   Every parse function returns the full shape above - details_lexer is the Pygments
 *   lexer the details highlight with, an empty string meaning server-side auto-detection.
 *
 *   show_spinner is optional and true by default - with false, the tooltip is not shown
 *   before the response arrives, so a caller showing its own indicator has the tooltip
 *   report the outcome only.
 *
 *   on_success and on_error are optional - on_success replaces the OK tooltip altogether,
 *   on_error runs before the error tooltip is rendered, e.g. to take the caller's own
 *   indicator down, the tooltip with its Show details link still following.
 *
 *   on_complete is optional too - it runs on either outcome, before the outcome is
 *   rendered and before on_success or on_error, e.g. to take the caller's own indicator
 *   down whichever way the request went.
 *
 *   min_wait_ms is optional and 0 by default - with a value, the outcome is not reported
 *   sooner than that many milliseconds after run() was called, so a caller showing its
 *   own spinner has it on screen for at least that long rather than flashing it.
 *
 *   $.fn.zato.action_runner.close_all();
 *
 * An on_success callback with work of its own to complete first, e.g. a copy to the clipboard,
 * reports the outcome of that work in the same tooltip with:
 *
 *   $.fn.zato.action_runner.show_success(instance, 'Done', 2000);
 *   $.fn.zato.action_runner.show_error(instance, result, 'Response');
 *
 * An action that sends its request on its own shows the same spinner and label with:
 *
 *   var instance = $.fn.zato.action_runner.show_busy(<element>, 'Saving', 'bottom');
 *   instance.destroy();
 */

(function() {

$.fn.zato.update_response_line_numbers = function(preElement) {
    var gutter = preElement.siblings('.invoker-modal-response-gutter');
    if (gutter.length === 0) {
        gutter = preElement.parent().find('.invoker-modal-response-gutter');
    }
    if (gutter.length === 0) {
        return;
    }
    var renderedText = preElement.text();
    if (!renderedText) {
        gutter.html('');
        return;
    }
    var lineCount = renderedText.split('\n').length;
    var lines = [];

    for (var lineIdx = 1; lineIdx <= lineCount; lineIdx++) {
        lines.push(lineIdx + ' ');
    }

    gutter.text(lines.join('\n'));
};

// Shared function to highlight an element via the server-side Pygments endpoint.
// Renders escaped plain text immediately, then replaces with highlighted HTML.
$.fn.zato.highlightElement = function(targetElement, text, lexer) {
    if (!text) {
        targetElement.html('');
        targetElement.removeClass('syntax-monokai');
        return;
    }

    // Render escaped plain text immediately ..
    var escapedText = _escape_html(text);
    targetElement.html(escapedText);
    targetElement.addClass('syntax-monokai');

    // .. build the POST data ..
    var postData = {text: text};
    if (lexer) {
        postData.lexer = lexer;
    }

    // .. then replace with Pygments-highlighted HTML.
    $.ajax({
        type: 'POST',
        url: '/zato/highlight/',
        data: postData,
        headers: {'X-CSRFToken': $.cookie('csrftoken')},
        dataType: 'json',
        success: function(data) {
            targetElement.html(data.html);
            targetElement.addClass('syntax-monokai');
        },
        error: function(jqXHR, textStatus, errorMessage) {
            console.warn('[highlightElement] AJAX error:', textStatus, errorMessage);
        }
    });
};

$.fn.zato.highlight_response = function(preElement, text) {
    if (!text) {
        preElement.html('');
        preElement.removeClass('syntax-monokai');
        $.fn.zato.update_response_line_numbers(preElement);
        return;
    }

    // Render escaped plain text immediately ..
    var escapedText = _escape_html(text);
    preElement.html(escapedText);
    preElement.addClass('syntax-monokai');
    $.fn.zato.update_response_line_numbers(preElement);

    // .. then replace with Pygments-highlighted HTML.
    $.ajax({
        type: 'POST',
        url: '/zato/highlight/',
        data: {text: text},
        headers: {'X-CSRFToken': $.cookie('csrftoken')},
        dataType: 'json',
        success: function(data) {
            preElement.html(data.html);
            preElement.addClass('syntax-monokai');
            $.fn.zato.update_response_line_numbers(preElement);
        },
        error: function(jqXHR, textStatus, errorMessage) {
            console.warn('[highlight_response] AJAX error:', textStatus, errorMessage);
        }
    });
};

var _spinner_svg = '<svg width="16" height="16" viewBox="0 0 16 16" style="animation:zato-spin .6s linear infinite;display:block">' +
    '<circle cx="8" cy="8" r="6" fill="none" stroke="rgba(255,255,255,0.25)" stroke-width="2"/>' +
    '<path d="M8 2a6 6 0 0 1 6 6" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>';

var _check_svg = '<svg width="14" height="14" viewBox="0 0 14 14" style="flex-shrink:0;margin-right:5px">' +
    '<circle cx="7" cy="7" r="7" fill="#22863a"/>' +
    '<path d="M4 7.2l2 2 4-4.4" fill="none" stroke="#fff" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';

var _error_svg = '<svg width="14" height="14" viewBox="0 0 14 14" style="flex-shrink:0;margin-right:5px">' +
    '<circle cx="7" cy="7" r="7" fill="#cb2431"/>' +
    '<path d="M4.5 4.5l5 5M9.5 4.5l-5 5" fill="none" stroke="#fff" stroke-width="1.5" stroke-linecap="round"/></svg>';

var _hide_timer = null;
var _active_instance = null;
var _details_store = {};
var _details_seq = 0;

// How wide the summary may render before it wraps onto the next line
var _error_label_max_width_px = 280;

// What run() falls back to when a caller leaves an option out
var _run_defaults = {
    data: '',
    details_modal_title: 'Response',
    spinner_label: 'Pinging ..',
    show_delay_ms: 0,
    min_wait_ms: 0,
    placement: 'top',
    success_hide_ms: 800
};

// What the details modal shows when the response body came back empty
var _empty_body_label = '(empty response)';

// What a plain-text response reads as when it came back empty
var _empty_ok_label = 'OK';
var _empty_error_label = 'Error';

// Reads one optional run() argument, falling back to the defaults above
function _opt(opts, name) {
    if(name in opts) {
        return opts[name];
    }
    return _run_defaults[name];
}

function _make_overlay_draggable($overlay) {
    var is_dragging = false;
    var offset_x = 0;
    var offset_y = 0;
    var $content = $overlay.find('.invoker-modal-content');
    var $header = $overlay.find('.invoker-modal-header');

    $header.on('mousedown', function(e) {
        if ($(e.target).is('button, input, a')) return;
        is_dragging = true;
        var rect = $content[0].getBoundingClientRect();
        offset_x = e.clientX - rect.left;
        offset_y = e.clientY - rect.top;
        $content.css({position: 'fixed', margin: '0', left: rect.left + 'px', top: rect.top + 'px', transform: 'none'});
        e.preventDefault();
    });

    $(document).on('mousemove.action_runner_drag', function(e) {
        if (!is_dragging) return;
        $content.css({left: (e.clientX - offset_x) + 'px', top: (e.clientY - offset_y) + 'px'});
    });

    $(document).on('mouseup.action_runner_drag', function() {
        is_dragging = false;
    });
}

function _escape_html(text) {
    return String(text == null ? '' : text)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}

function _default_parse(jqXHR, textStatus) {

    // A request that never reached the server has no response text at all
    var body = jqXHR.responseText;
    if(body === undefined) {
        body = '';
    }

    var is_http_ok = (jqXHR.status >= 200 && jqXHR.status < 300);

    var parsed = null;
    try {
        parsed = JSON.parse(body);
    } catch(e) {
        parsed = null;
    }

    // A JSON body is the backend's display-ready shape - a one-line summary for
    // the tippy, the full text for the details modal and the lexer the details
    // highlight with, all built by ping_json_response server-side. The transport
    // itself answered with 200 whatever the ping's outcome, so there is
    // no status code to show.
    if(parsed && typeof parsed === 'object') {
        return {
            is_success: parsed.is_success,
            label: parsed.message,
            details_title: parsed.message,
            details_body: parsed.details,
            details_lexer: parsed.details_lexer,
            status_code: 0
        };
    }

    // A plain-text body answers with itself
    if(is_http_ok) {
        var ok_label = body;
        if(ok_label === '') {
            ok_label = _empty_ok_label;
        }
        return {
            is_success: true,
            label: ok_label,
            details_title: '',
            details_body: body,
            details_lexer: '',
            status_code: jqXHR.status
        };
    }

    var error_label = body;
    if(error_label === '') {
        error_label = _empty_error_label;
    }
    return {
        is_success: false,
        label: error_label,
        details_title: error_label,
        details_body: body,
        details_lexer: '',
        status_code: jqXHR.status
    };
}

function _render_success(instance, label, hide_ms) {
    var html = '<div style="display:flex;align-items:center;justify-content:center;white-space:nowrap;font-size:13px;color:#fff;margin:-5px -9px;padding:5px 9px">' +
        _escape_html(label) + '</div>';
    instance.setContent(html);

    var hide = function() {
        $(document).off('mousedown.action_runner_success');
        instance.hide();
    };

    // A click anywhere takes the tooltip down before its time is up
    $(document).off('mousedown.action_runner_success').on('mousedown.action_runner_success', hide);
    _hide_timer = setTimeout(hide, hide_ms);
}

function _render_error(instance, label, details_id) {

    // The label wraps within the tippy's own width, so a long message never pushes
    // the tippy out of the page when the link sits at the table's edge
    var html = '<span style="display:inline-block;max-width:' + _error_label_max_width_px + 'px;' +
        'white-space:normal;word-break:break-word;text-align:left;font-size:13px;color:#f97583">' +
        _escape_html(label) + '</span>' +
        '<br><a href="javascript:void(0)" style="font-size:12px;margin-top:2px;display:inline-block" ' +
        'onclick="$.fn.zato.action_runner.show_details(\'' + details_id + '\')">Show details</a>';
    instance.setContent(html);
}

// The tooltip with a spinner and a label, which is not shown until its caller says so
function _new_busy(elem, label, placement) {

    var html = '<div style="display:flex;align-items:center;justify-content:center;white-space:nowrap;font-size:13px;color:#fff;margin:-5px -9px;padding:5px 9px">' +
        _spinner_svg + '<span style="margin-left:5px">' + _escape_html(label) + '</span></div>';

    var out = tippy(elem, {
        content: html,
        allowHTML: true,
        placement: placement,
        trigger: 'manual',
        arrow: true,
        animation: 'fade',
        duration: [50, 50],
        hideOnClick: false,
        interactive: true,
        appendTo: document.body,
        zIndex: 100001,
    });
    return out;
}

$.fn.zato.action_runner = {

    show_busy: function(elem, label, placement) {
        var out = _new_busy(elem, label, placement);
        out.show();
        return out;
    },

    // Replaces what the tooltip shows with the label and hides the tooltip after hide_ms
    show_success: function(instance, label, hide_ms) {
        instance.show();
        _render_success(instance, label, hide_ms);
    },

    // Replaces what the tooltip shows with the error of the result and its Show details link
    show_error: function(instance, result, details_modal_title) {
        instance.show();
        _details_seq += 1;
        var details_id = 'action-details-' + _details_seq + '-' + Date.now();
        _details_store[details_id] = {
            title: details_modal_title,
            body: result.details_body,
            lexer: result.details_lexer,
            status_code: result.status_code,
            instance: instance
        };
        _render_error(instance, result.label, details_id);
    },

    run: function(opts) {

        var link_elem = opts.link_elem;
        var url = opts.url;
        var data = _opt(opts, 'data');
        var details_modal_title = _opt(opts, 'details_modal_title');
        var spinner_label = _opt(opts, 'spinner_label');
        var show_delay_ms = _opt(opts, 'show_delay_ms');
        var min_wait_ms = _opt(opts, 'min_wait_ms');
        var placement = _opt(opts, 'placement');
        var success_hide_ms = _opt(opts, 'success_hide_ms');

        var started_at = Date.now();

        var parse = _default_parse;
        if('parse' in opts) {
            parse = opts.parse;
        }

        var on_success = null;
        if('on_success' in opts) {
            on_success = opts.on_success;
        }

        var on_error = null;
        if('on_error' in opts) {
            on_error = opts.on_error;
        }

        var on_complete = null;
        if('on_complete' in opts) {
            on_complete = opts.on_complete;
        }

        // The caller may show an indicator of its own, in which case the tooltip
        // stays hidden until there is an outcome to report
        var show_spinner = true;
        if('show_spinner' in opts) {
            show_spinner = opts.show_spinner;
        }

        console.log('[action_runner] run: url=' + url + ' data_length=' + data.length + ' has_on_success=' + !!on_success);
        console.log('[action_runner] run: link_elem=' + (link_elem ? link_elem.tagName + '.' + link_elem.className : 'null'));
        console.log('[action_runner] run: tippy available=' + (typeof tippy !== 'undefined'));

        var use_tippy = link_elem && (typeof tippy !== 'undefined');

        if(!use_tippy) {
            console.log('[action_runner] run: no tippy, using fallback');
            var fallback_callback = function(jqXHR, textStatus) {
                console.log('[action_runner] fallback callback: status=' + jqXHR.status + ' textStatus=' + textStatus);
                var r = parse(jqXHR, textStatus);
                $.fn.zato.user_message(r.is_success, r.label);
            };
            $.fn.zato.post(url, fallback_callback, data, 'text', true);
            return;
        }

        if(_hide_timer) {
            clearTimeout(_hide_timer);
            _hide_timer = null;
        }

        if(link_elem._tippy) {
            link_elem._tippy.hide();
            link_elem._tippy.destroy();
        }

        $.fn.zato.action_runner.close_details();

        var instance = _new_busy(link_elem, spinner_label, placement);

        _active_instance = instance;

        // A lead-in delay means the spinner shows up only for requests that actually take
        // a while - anything that completes sooner never flashes it at all.
        var show_timer = null;
        if(!show_spinner) {
            // The caller has its own indicator on screen - nothing to show yet
        }
        else if(show_delay_ms) {
            show_timer = setTimeout(function() {
                show_timer = null;
                instance.show();
            }, show_delay_ms);
        }
        else {
            instance.show();
        }

        var callback = function(jqXHR, textStatus) {
            console.log('[action_runner] callback: status=' + jqXHR.status + ' textStatus=' + textStatus);

            // The response beat the lead-in - the spinner is no longer needed.
            if(show_timer) {
                clearTimeout(show_timer);
                show_timer = null;
            }

            var r = parse(jqXHR, textStatus);
            console.log('[action_runner] callback: parsed is_success=' + r.is_success + ' label=' + r.label.substring(0, 100));

            var report = function() {

                if(on_complete) {
                    on_complete(instance, r);
                }

                if(r.is_success) {
                    if(on_success) {
                        on_success(instance, r);
                    } else {
                        $.fn.zato.action_runner.show_success(instance, r.label, success_hide_ms);
                    }
                } else {
                    if(on_error) {
                        on_error(instance, r);
                    }
                    $.fn.zato.action_runner.show_error(instance, r, details_modal_title);
                }
            };

            // The outcome waits until the caller's indicator has been on screen for
            // its minimum, so a fast response does not flash it
            var elapsed = Date.now() - started_at;
            var remaining = Math.max(0, min_wait_ms - elapsed);

            if(remaining) {
                setTimeout(report, remaining);
            } else {
                report();
            }
        };

        $.fn.zato.post(url, callback, data, 'text', true);
    },

    show_details: function(details_id) {

        var details = _details_store[details_id];
        if(!details) {
            return;
        }

        if(details.instance) {
            details.instance.hide();
        }

        $.fn.zato.action_runner.close_details();

        var body_text = details.body;
        if(body_text === '') {
            body_text = _empty_body_label;
        }

        var title_text = details.title;

        // A status of 0 means the request never reached the server, so there is nothing to show
        if(details.status_code) {
            title_text += ': ' + details.status_code;
        }
        var escapedTitle = _escape_html(title_text);

        var $overlay = $('<div class="invoker-modal-overlay" data-action-runner-overlay="1" style="z-index:100001">' +
            '<div class="invoker-modal-backdrop"></div>' +
            '<div class="invoker-modal-content" style="width:750px;max-height:80vh;display:flex;flex-direction:column;resize:both;overflow:hidden">' +
                '<div class="invoker-modal-header" style="flex-shrink:0">' +
                    '<h2>' + escapedTitle + '</h2>' +
                    '<button class="invoker-modal-close-button"></button>' +
                '</div>' +
                '<div class="invoker-modal-body" style="flex:1;min-height:0;display:flex;flex-direction:column;overflow:hidden">' +
                    '<div class="invoker-modal-response-header" style="flex-shrink:0">' +
                        '<span class="invoker-modal-response-label">Response body</span>' +
                    '</div>' +
                    // Error text wraps rather than scrolling sideways, so there is no line gutter here -
                    // wrapped lines would not align with it anyway
                    '<div class="invoker-modal-response-wrap" style="flex:1;min-height:0;overflow:auto">' +
                        '<pre class="invoker-modal-response-pre" style="white-space:pre-wrap;word-break:break-word"></pre>' +
                    '</div>' +
                    '<div class="invoker-modal-buttons" style="flex-shrink:0">' +
                        '<button type="button" class="zato-action-button invoker-modal-response-copy">Copy</button>' +
                    '</div>' +
                '</div>' +
            '</div>' +
        '</div>');

        $overlay.find('.invoker-modal-backdrop').on('click', function() {
            $.fn.zato.action_runner.close_details();
        });

        $overlay.find('.invoker-modal-close-button').on('click', function() {
            $.fn.zato.action_runner.close_details();
        });

        $overlay.find('.invoker-modal-response-copy').on('click', function() {
            var text = $overlay.find('.invoker-modal-response-pre').text();
            var copy_button = this;
            navigator.clipboard.writeText(text).then(function() {
                if(typeof tippy !== 'undefined') {
                    var t = tippy(copy_button, {
                        content: 'Copied to clipboard',
                        theme: 'flash',
                        arrow: false,
                        trigger: 'manual',
                        placement: 'top',
                        animation: 'fade',
                        duration: [50, 50],
                        appendTo: document.body,
                        zIndex: 100002,
                    });
                    t.show();
                    setTimeout(function() { t.hide(); setTimeout(function() { t.destroy(); }, 100); }, 1500);
                }
            });
        });

        $('body').append($overlay);

        var $pre = $overlay.find('.invoker-modal-response-pre');

        // The backend picked the lexer along with the details themselves
        $.fn.zato.highlightElement($pre, body_text, details.lexer);

        _make_overlay_draggable($overlay);
    },

    close_details: function() {
        $('[data-action-runner-overlay]').remove();
        $(document).off('mousemove.action_runner_drag mouseup.action_runner_drag');
    },

    close_all: function() {
        $(document).off('mousedown.action_runner_success');
        if(_hide_timer) {
            clearTimeout(_hide_timer);
            _hide_timer = null;
        }
        if(_active_instance) {
            try { _active_instance.hide(); } catch(e) {}
            try { _active_instance.destroy(); } catch(e) {}
            _active_instance = null;
        }
        $.fn.zato.action_runner.close_details();
    }

};

$(document).on('keydown.action_runner_esc', function(e) {
    if(e.key === 'Escape') {
        $.fn.zato.action_runner.close_all();
    }
});

})();
