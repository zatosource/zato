
// Dashboard kit - a form's own select element shown as a text input that opens the
// kit's menu. The select element stays in the form, hidden, and remains what the form
// reads and submits. The input shows the picked option, and while it has the focus,
// its text filters the menu. Loaded after dashboard-kit/select.js.

(function() {
    var ns = $.fn.zato.dashboard_kit;
    var select = ns.select;

    select.native = {};

    select.native.config = {

        // The look shared with the rate-limiting input and the class the input is found by
        input_class: 'dashboard-select-input dashboard-native-select',
        trigger_selector: '.dashboard-native-select',

        // The input's ID is the ID of its select element followed by this suffix
        trigger_id_suffix: '-picker',

        // The class of a select element that an input is shown for
        source_class: 'dashboard-native-select-source',

        // The class of a select element that keeps its native look
        plain_class: 'dashboard-select-plain',

        // Fired on a select element by whoever replaces its options or sets its value
        updated_event: 'zato:select-updated',

        // The keys that open the menu from the input while the menu is closed
        open_keys: ['Enter', 'ArrowDown'],

        // What the menu shows for an option without text
        empty_label: '---',

        // The value of the empty choice, which is shown muted as no real option
        empty_value: '',

        // The class that marks the input while it shows a picked option rather than a filter
        picked_class: 'dashboard-native-select-picked',

        // The keys that start a filter by removing the picked option's text
        clearing_keys: ['Backspace', 'Delete'],

        // The selects of the forms list each option on one line in the value accent
        form_options: {item_style: 'value'}
    };

    // ////////////////////////////////////////////////////////////////////////

    var label_of = function(option) {
        var out = option.text;

        if (out === '') {
            out = select.native.config.empty_label;
        }

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    var item_of = function(option) {
        var out = {
            value: option.value,
            label: label_of(option),
            muted: option.value === select.native.config.empty_value
        };

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The element's options as the menu's groups. An optgroup is a group named by its
       label, and the options outside of any optgroup form unnamed groups in the order
       they appear in. A disabled option is not offered. */
    var groups_of = function(element) {
        var out = [];
        var loose_group = null;

        for (var child_idx = 0; child_idx < element.children.length; child_idx++) {
            var child = element.children[child_idx];

            if (child.tagName === 'OPTGROUP') {
                var named_group = {group: child.label, items: []};

                for (var option_idx = 0; option_idx < child.children.length; option_idx++) {
                    var grouped_option = child.children[option_idx];

                    if (!grouped_option.disabled) {
                        named_group.items.push(item_of(grouped_option));
                    }
                }

                out.push(named_group);
                loose_group = null;
                continue;
            }

            if (child.disabled) {
                continue;
            }

            if (loose_group === null) {
                loose_group = {group: '', items: []};
                out.push(loose_group);
            }

            loose_group.items.push(item_of(child));
        }

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    select.native.trigger_of = function(element) {
        var out = document.getElementById(element.id + select.native.config.trigger_id_suffix);
        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The input shows the element's picked option as its text, and the empty choice
       as its placeholder in the placeholder's muted ink, until the focus clears it */
    var refresh = function(element) {
        var config = select.native.config;
        var input = select.native.trigger_of(element);
        var is_picked = element.selectedIndex !== -1 && element.value !== config.empty_value;
        var label = config.empty_label;

        if (element.selectedIndex !== -1) {
            label = label_of(element.options[element.selectedIndex]);
        }

        if (is_picked) {
            input.value = label;
            input.placeholder = '';
        }
        else {
            input.value = '';
            input.placeholder = label;
        }

        input.classList.toggle(config.picked_class, is_picked);
        input.disabled = element.disabled;

        if (element.disabled && select.activeAnchor() === input) {
            select.hide_menu();
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A key that types a character into the input, as opposed to a shortcut */
    var is_typed_character = function(event) {
        if (event.key.length !== 1) {
            return false;
        }

        if (event.metaKey) {
            return false;
        }

        // AltGr reports Ctrl and Alt together and types characters of its own
        if (event.ctrlKey && !event.altKey) {
            return false;
        }

        return true;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A pick sets the element's value and fires change on it, which listeners added
       with jQuery and natively both receive. A pick of the value already picked
       changes nothing but still shows it in the input again. */
    var pick = function(element, value) {
        if (value === element.value) {
            $(element).trigger(select.native.config.updated_event);
            return;
        }

        element.value = value;

        var change_event = new Event('change', {bubbles: true});
        element.dispatchEvent(change_event);
    };

    // ////////////////////////////////////////////////////////////////////////

    /* Opens the menu narrowed by the filter, rebuilt on every keystroke */
    var open_menu = function(element, input, options, filter) {
        select.show_menu({
            anchor: input,
            groups: groups_of(element),
            filter: filter,
            on_select: function(value) {
                pick(element, value);
            },
            excluded: null,
            keep_open: false,
            toggle_pick: false,
            item_style: options.item_style,
            is_picked: function(value) {
                return value === element.value;
            },
            get_state: null,
            with_filter: false,
            on_close: null
        });

        // A filter that nothing matches opens no menu
        var menu = document.getElementById(select.menuId);

        if (menu === null) {
            return;
        }

        // The arrow keys and Enter start from the first row matching the filter,
        // or from the picked row while nothing is typed, which the menu scrolls to
        var active_row = menu.querySelector('.zato-dropdown-item');

        if (filter === '') {
            var picked_row = menu.querySelector('.zato-dropdown-item-selected');

            if (picked_row !== null) {
                active_row = picked_row;
            }
        }

        active_row.classList.add(select.activeRowClass);
        active_row.scrollIntoView({block: 'nearest'});
    };

    // ////////////////////////////////////////////////////////////////////////

    /* Shows an input for the select element, which must have an ID. options:
         item_style: 'text' or 'value', as in show_menu
       A select element that already has its input only has the input refreshed. */
    select.native.enhance = function(element, options) {
        var config = select.native.config;

        if (element.classList.contains(config.source_class)) {
            refresh(element);
            return;
        }

        var input = document.createElement('input');
        input.type = 'text';
        input.className = config.input_class;
        input.id = element.id + config.trigger_id_suffix;
        input.autocomplete = 'off';
        input.spellcheck = false;

        // The input shows either the picked option or a filter that is being typed,
        // and only the latter narrows the menu
        var is_filtering = false;

        var current_filter = function() {
            if (is_filtering) {
                return input.value;
            }

            return '';
        };

        var start_filter = function() {
            is_filtering = true;
            input.classList.remove(config.picked_class);
            open_menu(element, input, options, input.value);
        };

        // The focus opens the whole menu, with the picked option in the input
        // and the empty choice's placeholder cleared ..
        input.addEventListener('focus', function() {
            is_filtering = false;
            input.placeholder = '';
            open_menu(element, input, options, '');
        });

        // .. a click into the input after a pick opens the menu again ..
        input.addEventListener('click', function() {
            if (select.activeAnchor() !== input) {
                input.placeholder = '';
                open_menu(element, input, options, current_filter());
            }
        });

        // .. every keystroke narrows the menu afresh ..
        input.addEventListener('input', start_filter);

        input.addEventListener('keydown', function(event) {
            var is_open = select.activeAnchor() === input;
            var shows_pick = !is_filtering && input.classList.contains(config.picked_class);

            // .. the picked option's text gives way to the first character typed,
            // which the input event then makes the filter ..
            if (shows_pick && is_typed_character(event)) {
                input.value = '';
            }

            // .. or to a key that removes text, which starts an empty filter ..
            if (shows_pick && config.clearing_keys.indexOf(event.key) !== -1) {
                event.preventDefault();
                input.value = '';
                start_filter();
                return;
            }

            // .. Escape puts the menu away and nothing else, not the dialog the input is in ..
            if (event.key === 'Escape' && is_open) {
                event.preventDefault();
                event.stopPropagation();
                select.hide_menu();
                return;
            }

            // .. an open menu is driven by the document's own keyboard handler ..
            if (is_open) {
                return;
            }

            if (config.open_keys.indexOf(event.key) === -1) {
                return;
            }

            // .. the key that opens the menu goes no further - neither to the document's
            // handler, which would pick the row it starts on, nor to the form the input is in ..
            event.preventDefault();
            event.stopPropagation();

            open_menu(element, input, options, current_filter());
        });

        // .. and leaving the input puts the menu away and shows the picked option again.
        input.addEventListener('blur', function() {
            if (select.activeAnchor() === input) {
                select.hide_menu();
            }

            is_filtering = false;
            refresh(element);
        });

        element.classList.add(config.source_class);
        element.parentNode.insertBefore(input, element.nextSibling);

        // A pick, or a value or options set by the page, ends any filter being typed
        var on_element_changed = function() {
            is_filtering = false;
            refresh(element);
        };

        $(element).on('change.dashboardNativeSelect', on_element_changed);
        $(element).on(config.updated_event + '.dashboardNativeSelect', on_element_changed);

        refresh(element);
    };

    // ////////////////////////////////////////////////////////////////////////
})();
