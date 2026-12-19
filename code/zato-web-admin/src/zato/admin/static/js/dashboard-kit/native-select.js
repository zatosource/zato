
// Dashboard kit - a form's own select element shown as the kit's select. The element
// stays in the form, hidden, and remains what the form reads and submits. The trigger
// next to it shows the picked option and opens the shared menu over the element's options.
// Loaded after dashboard-kit/select.js.

(function() {
    var ns = $.fn.zato.dashboard_kit;
    var select = ns.select;

    select.native = {};

    select.native.config = {

        // The kit's layout, the kit's face and the class the trigger is found by
        trigger_class: 'dashboard-select-trigger dashboard-select-face dashboard-native-select',
        trigger_selector: '.dashboard-native-select',

        // The trigger's ID is the ID of its select element followed by this suffix
        trigger_id_suffix: '-picker',

        // The class of a select element that a trigger is shown for
        source_class: 'dashboard-native-select-source',

        // The class of a select element that keeps its native look
        plain_class: 'dashboard-select-plain',

        disabled_class: 'dashboard-select-trigger-disabled',

        // Fired on a select element by whoever replaces its options or sets its value
        updated_event: 'zato:select-updated',

        // The keys that open the menu from a focused trigger
        open_keys: ['Enter', ' ', 'ArrowDown'],

        // What a trigger or a row shows for no option picked or an option without text
        empty_label: '---',

        // The selects of the forms list each option on one line in the value accent,
        // under a filter box
        form_options: {item_style: 'value', with_filter: true}
    };

    var event_namespace = '.dashboardNativeSelect';

    // ////////////////////////////////////////////////////////////////////////

    var label_of = function(option) {
        var out = option.text;

        if (out === '') {
            out = select.native.config.empty_label;
        }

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
                        named_group.items.push({value: grouped_option.value, label: label_of(grouped_option)});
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

            loose_group.items.push({value: child.value, label: label_of(child)});
        }

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    select.native.trigger_of = function(element) {
        var out = document.getElementById(element.id + select.native.config.trigger_id_suffix);
        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The trigger shows the element's picked option and its disabled state */
    var refresh = function(element) {
        var config = select.native.config;
        var trigger = select.native.trigger_of(element);
        var value_span = trigger.querySelector('.dashboard-native-select-value');

        if (element.selectedIndex === -1) {
            value_span.textContent = config.empty_label;
        }
        else {
            value_span.textContent = label_of(element.options[element.selectedIndex]);
        }

        trigger.classList.toggle(config.disabled_class, element.disabled);

        if (element.disabled) {
            trigger.tabIndex = -1;
        }
        else {
            trigger.tabIndex = 0;
        }

        // A disabled select with its menu open loses the menu
        if (element.disabled && select.activeAnchor() === trigger) {
            select.hide_menu();
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A pick sets the element's value and fires change on it, which listeners added
       with jQuery and natively both receive */
    var pick = function(element, value) {
        if (value === element.value) {
            return;
        }

        element.value = value;

        var change_event = new Event('change', {bubbles: true});
        element.dispatchEvent(change_event);
    };

    // ////////////////////////////////////////////////////////////////////////

    var open_menu = function(element, trigger, options) {
        select.show_menu({
            anchor: trigger,
            groups: groups_of(element),
            filter: '',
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
            with_filter: options.with_filter,

            // The filter box goes away with the menu, and the focus it had returns
            // to the trigger, so the keyboard continues from where the menu was opened
            on_close: function() {
                if (document.activeElement === document.body) {
                    trigger.focus();
                }
            }
        });

        // A menu without a filter box and without options does not open
        var menu = document.getElementById(select.menuId);

        if (menu === null) {
            return;
        }

        trigger.classList.add(select.openClass);

        // The arrow keys start from the picked row, which the menu scrolls to
        var picked_row = menu.querySelector('.zato-dropdown-item-selected');

        if (picked_row !== null) {
            picked_row.classList.add(select.activeRowClass);
            picked_row.scrollIntoView({block: 'nearest'});
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* Shows a trigger for the select element, which must have an ID. options:
         item_style:  'text' or 'value', as in show_menu
         with_filter: put a filter box at the top of the menu
       A select element that already has its trigger only has the trigger refreshed. */
    select.native.enhance = function(element, options) {
        var config = select.native.config;

        if (element.classList.contains(config.source_class)) {
            refresh(element);
            return;
        }

        var trigger = document.createElement('span');
        trigger.className = config.trigger_class;
        trigger.id = element.id + config.trigger_id_suffix;

        var value_span = document.createElement('span');
        value_span.className = 'dashboard-native-select-value';
        trigger.appendChild(value_span);

        // The chevron is drawn by the stylesheet, not a glyph, so it can turn over
        var chevron = document.createElement('span');
        chevron.className = 'dashboard-select-chevron';
        trigger.appendChild(chevron);

        // The trigger is also how an open menu is put away
        trigger.onclick = function() {
            if (select.activeAnchor() === trigger) {
                select.hide_menu();
                return;
            }

            open_menu(element, trigger, options);
        };

        trigger.addEventListener('keydown', function(event) {

            // An open menu is driven by the document's own keyboard handler ..
            if (document.getElementById(select.menuId) !== null) {
                return;
            }

            if (config.open_keys.indexOf(event.key) === -1) {
                return;
            }

            // .. and the key that opens the menu goes no further - neither to the
            // document's handler, which would pick the row it starts on,
            // nor to the dialog or the form the trigger is in.
            event.preventDefault();
            event.stopPropagation();

            open_menu(element, trigger, options);
        });

        element.classList.add(config.source_class);
        element.parentNode.insertBefore(trigger, element.nextSibling);

        $(element).on('change' + event_namespace, function() {
            refresh(element);
        });

        $(element).on(config.updated_event + event_namespace, function() {
            refresh(element);
        });

        refresh(element);
    };

    // ////////////////////////////////////////////////////////////////////////
})();
