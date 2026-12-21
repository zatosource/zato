
// Dashboard kit - a form's own select element shown as a text input that opens the
// kit's menu. The select element stays in the form, hidden, and remains what the form
// reads and submits. The input shows the picked option, and while it has the focus,
// its text filters the menu. Loaded after dashboard-kit/select.js.

(function() {
    var ns = $.fn.zato.dashboard_kit;
    var select = ns.select;
    var chips = select.native_chips;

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

        // The selects of the forms list each option on one line in the plain ink of a form
        form_options: {item_style: 'text'},

        // The element the input and the chip of its picked option are in
        host_class: 'dashboard-native-select-host',

        // A select with this class shows each of its optgroups as a tab of the menu
        tabbed_class: 'dashboard-select-tabbed',

        // What a tab without options says, followed by the tab's own label,
        // and what a tab says when the filter leaves out all of its options
        empty_tab_prefix: 'No ',
        no_match_label: 'No matches',

        // A tabbed select keeps the input whose ID is its own followed by this suffix
        // set to the type of the picked option, read from the option's attribute in the chips' config
        type_input_suffix: '_type',

        // The type of the empty choice and of an option without one
        empty_type: '',

        // A field that applies to one type of a tabbed select's options has the ID of the select
        // in the first attribute and the type in the second, and it is disabled while another type is picked
        dependent_select_attribute: 'data-type-of',
        dependent_type_attribute: 'data-type-required',

        // The class of the text a row shows dimmed after its label, read from the option's attribute in the chips' config
        detail_class: 'zato-dropdown-item-detail'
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

    /* An item's value is the index of its option, which tells apart options of one value in two groups */
    var item_of = function(option) {
        var config = select.native.config;
        var security = chips.security_of(option);
        var label = label_of(option);
        var chip = null;

        if (security !== null) {
            chip = security.kind;
            label = security.name;
        }

        var out = {
            value: String(option.index),
            label: label,
            muted: option.value === config.empty_value,
            chip: chip,
            detail: option.getAttribute(chips.config.detail_attribute)
        };

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A row has the chip of its security definition's type before its text, and its detail dimmed after it */
    var decorate_row = function(row, text_span, item) {
        var config = select.native.config;

        if (item.chip !== null) {
            var chip = chips.make_chip(item.chip);
            row.insertBefore(chip, text_span);
        }

        if (item.detail !== null) {
            var detail_span = document.createElement('span');
            detail_span.className = config.detail_class;
            detail_span.textContent = item.detail;
            text_span.appendChild(detail_span);
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A select of security definitions has an option of at least one of them, or of no security definition */
    var is_security_select = function(element) {
        for (var option_idx = 0; option_idx < element.options.length; option_idx++) {
            if (chips.security_of(element.options[option_idx]) !== null) {
                return true;
            }
        }

        return false;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The element's options as the menu's groups. An optgroup is a group named by its
       label, and the options outside of any optgroup form unnamed groups in the order
       they appear in. A disabled option is not offered. */
    var groups_of = function(element) {
        var config = select.native.config;
        var out = [];
        var loose_group = null;

        // A select of security definitions does not offer the empty choice
        var skips_empty = is_security_select(element);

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

            if (skips_empty && child.value === config.empty_value) {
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

    var is_tabbed = function(element) {
        var out = element.classList.contains(select.native.config.tabbed_class);
        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The index of the optgroup the picked option is in, which is the tab the menu opens on,
       or the first tab while no option in an optgroup is picked */
    var picked_tab_of = function(element) {
        var out = 0;

        if (element.selectedIndex === -1) {
            return out;
        }

        var parent = element.options[element.selectedIndex].parentNode;
        var tab_idx = 0;

        for (var child_idx = 0; child_idx < element.children.length; child_idx++) {
            var child = element.children[child_idx];

            if (child.tagName !== 'OPTGROUP') {
                continue;
            }

            if (child === parent) {
                out = tab_idx;
            }

            tab_idx++;
        }

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    select.native.trigger_of = function(element) {
        var out = document.getElementById(element.id + select.native.config.trigger_id_suffix);
        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A tabbed select's type input has the type of the picked option, and the fields that apply
       to one type only are enabled while that type is picked */
    var refresh_type = function(element) {
        var config = select.native.config;
        var type_input = document.getElementById(element.id + config.type_input_suffix);
        var type = config.empty_type;

        if (element.selectedIndex !== -1) {
            var picked_type = element.options[element.selectedIndex].getAttribute(chips.config.type_attribute);

            if (picked_type !== null) {
                type = picked_type;
            }
        }

        type_input.value = type;

        var dependent_selector = '[' + config.dependent_select_attribute + '="' + element.id + '"]';
        var dependent_list = document.querySelectorAll(dependent_selector);

        for (var dependent_idx = 0; dependent_idx < dependent_list.length; dependent_idx++) {
            var dependent = dependent_list[dependent_idx];
            dependent.disabled = dependent.getAttribute(config.dependent_type_attribute) !== type;
            $(dependent).trigger(config.updated_event);
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The input shows the element's picked option as its text, with the chip of its security definition
       or of its handler before it and its detail after it, and the empty choice as its placeholder
       in the placeholder's muted ink */
    var refresh = function(element) {
        var config = select.native.config;
        var input = select.native.trigger_of(element);
        var is_picked = element.selectedIndex !== -1 && element.value !== config.empty_value;
        var label = config.empty_label;
        var chip = null;
        var detail = null;

        if (element.selectedIndex !== -1) {
            var option = element.options[element.selectedIndex];
            var security = chips.security_of(option);

            label = label_of(option);

            if (security !== null) {
                chip = security.kind;
                label = security.name;
            }

            // Only the options of a tabbed select are handlers
            if (is_tabbed(element)) {
                var handler = chips.handler_of(option);

                if (handler !== null) {
                    chip = handler;
                    detail = option.getAttribute(chips.config.detail_attribute);
                }
            }
        }

        if (is_picked) {
            input.value = label;
            input.placeholder = '';
            chips.show_chip(input, chip);
            chips.show_detail(input, detail);
        }
        else {
            input.value = '';
            input.placeholder = label;
            chips.show_chip(input, null);
            chips.show_detail(input, null);
        }

        // A select of security definitions shows nothing while its empty choice is picked
        if (!is_picked && is_security_select(element)) {
            input.placeholder = '';
        }

        input.disabled = element.disabled;

        if (is_tabbed(element)) {
            refresh_type(element);
        }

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

    /* A pick sets the element's picked option by its index and fires change on it, which
       listeners added with jQuery and natively both receive. A pick of the option already
       picked changes nothing but still shows it in the input again. */
    var pick = function(element, value) {
        var option_idx = parseInt(value, 10);

        if (option_idx === element.selectedIndex) {
            $(element).trigger(select.native.config.updated_event);
            return;
        }

        element.selectedIndex = option_idx;

        var change_event = new Event('change', {bubbles: true});
        element.dispatchEvent(change_event);
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The tabs of a tabbed select, one for each of its optgroups, and the options of the active one
       as the menu's only group. state.active_tab is the tab the menu stands on, null until it opens. */
    var tabs_of = function(element, input, options, filter, state, groups) {
        var config = select.native.config;
        var tab_groups = [];
        var labels = [];

        for (var group_idx = 0; group_idx < groups.length; group_idx++) {
            var group = groups[group_idx];

            if (group.group !== '') {
                tab_groups.push(group);
                labels.push(group.group);
            }
        }

        if (state.active_tab === null) {
            state.active_tab = picked_tab_of(element);
        }

        var active_group = tab_groups[state.active_tab];

        // A tab without options names them, and a tab whose options the filter all leaves out says so
        var empty_label = config.no_match_label;

        if (active_group.items.length === 0) {
            empty_label = config.empty_tab_prefix + active_group.group.toLowerCase();
        }

        var out = {
            tabs: {
                labels: labels,
                active: state.active_tab,
                empty_label: empty_label,
                on_pick: function(tab_idx, typed_filter) {
                    state.active_tab = tab_idx;
                    open_menu(element, input, options, typed_filter, state);
                }
            },

            // The tab names the group, so the group has no header of its own
            groups: [{group: '', items: active_group.items}]
        };

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A select with more options than the kit's threshold has a filter box in its menu */
    var has_filter = function(element) {
        var out = element.options.length > select.filterThreshold;
        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* Opens the menu narrowed by the filter, or redraws the open menu in place on a pick of a tab */
    var open_menu = function(element, input, options, filter, state) {
        var groups = groups_of(element);
        var tabs = null;
        var with_filter = has_filter(element);

        if (is_tabbed(element)) {
            var tabbed = tabs_of(element, input, options, filter, state, groups);
            tabs = tabbed.tabs;
            groups = tabbed.groups;
        }

        select.refill_menu({
            anchor: input,
            groups: groups,
            filter: filter,
            on_select: function(value) {
                pick(element, value);
            },
            excluded: null,
            keep_open: false,
            toggle_pick: false,
            item_style: options.item_style,
            is_picked: function(value) {
                return value === String(element.selectedIndex);
            },
            get_state: null,
            with_filter: with_filter,
            on_close: function() {
                on_menu_closed(input, state, with_filter);
            },
            tabs: tabs,
            decorate_row: decorate_row
        });

        var menu = document.getElementById(select.menuId);

        if (menu === null) {
            return;
        }

        // Tab in the filter box puts the menu away and moves on from the input, as from any field
        if (with_filter) {
            menu.querySelector('.dashboard-select-filter').addEventListener('keydown', function(event) {
                if (event.key === 'Tab') {
                    select.hide_menu();
                }
            });
        }

        // The arrow keys and Enter start from the first row matching the filter,
        // or from the picked row while nothing is typed, which the menu scrolls to,
        // and a tab without rows has no row to start from
        var active_row = menu.querySelector('.zato-dropdown-item');

        if (active_row === null) {
            return;
        }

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

    /* The focus goes back to the input from the filter box that the closed menu took away,
       and the next menu opens on the tab of the picked option again */
    var on_menu_closed = function(input, state, with_filter) {
        state.active_tab = null;

        if (!with_filter) {
            return;
        }

        if (document.activeElement === document.body) {
            input.focus();
        }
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

        var host = document.createElement('span');
        host.className = config.host_class;

        // The input only shows the picked option, and the filter is typed into the menu's own box
        var input = document.createElement('input');
        input.type = 'text';
        input.className = config.input_class;
        input.id = element.id + config.trigger_id_suffix;
        input.readOnly = true;
        input.autocomplete = 'off';
        input.spellcheck = false;

        host.appendChild(input);

        // The tab the menu of a tabbed select stands on, chosen anew each time the menu opens
        var state = {active_tab: null};

        // A press on the input opens the menu, or puts away the menu it already has ..
        input.addEventListener('mousedown', function(event) {
            if (input.disabled) {
                return;
            }

            event.preventDefault();

            if (select.activeAnchor() === input) {
                select.hide_menu();
                return;
            }

            input.focus();
            open_menu(element, input, options, '', state);
        });

        input.addEventListener('keydown', function(event) {
            var is_open = select.activeAnchor() === input;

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

            // .. a character typed into the input opens the menu with the character in its filter box ..
            if (is_typed_character(event) && has_filter(element)) {
                event.preventDefault();
                open_menu(element, input, options, event.key, state);
                return;
            }

            if (config.open_keys.indexOf(event.key) === -1) {
                return;
            }

            // .. and the key that opens the menu goes no further - neither to the document's
            // handler, which would pick the row it starts on, nor to the form the input is in.
            event.preventDefault();
            event.stopPropagation();

            open_menu(element, input, options, '', state);
        });

        // A menu without a filter box goes away with the focus leaving its input
        input.addEventListener('blur', function(event) {
            if (select.activeAnchor() !== input) {
                return;
            }

            var menu = document.getElementById(select.menuId);

            if (!menu.contains(event.relatedTarget)) {
                select.hide_menu();
            }
        });

        element.classList.add(config.source_class);
        element.parentNode.insertBefore(host, element.nextSibling);

        // A pick, or a value or options set by the page, is shown in the input
        var on_element_changed = function() {
            refresh(element);
        };

        $(element).on('change.dashboardNativeSelect', on_element_changed);
        $(element).on(config.updated_event + '.dashboardNativeSelect', on_element_changed);

        refresh(element);
    };

    // ////////////////////////////////////////////////////////////////////////
})();
