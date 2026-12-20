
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

        // The selects of the forms list each option on one line in the plain ink of a form
        form_options: {item_style: 'text'},

        // The element the input and the chip of its picked option are in
        host_class: 'dashboard-native-select-host',

        // The input while a chip stands before its text
        chipped_class: 'dashboard-native-select-chipped',

        // A select with this class shows each of its optgroups as a tab of the menu
        tabbed_class: 'dashboard-select-tabbed',

        // What a tab without options says, followed by the tab's own label,
        // and what a tab says when the filter leaves out all of its options
        empty_tab_prefix: 'No ',
        no_match_label: 'No matches',

        // A tabbed select keeps the input whose ID is its own followed by this suffix
        // set to the type of the picked option, read from the option's attribute
        type_input_suffix: '_type',
        type_attribute: 'data-type',

        // The type of the empty choice and of an option without one
        empty_type: '',

        // The attribute of an option with the text shown dimmed after its label
        detail_attribute: 'data-detail',
        detail_class: 'zato-dropdown-item-detail',

        // The value of an option for a security definition is its type, this separator and its ID,
        // and its text may start with the name of the type and this separator
        security_separator: '/',

        // The chip of a security definition's type - its class, followed by the type's tone
        chip_class: 'dashboard-security-chip',

        // The types of security definitions - the name each one's options may start with,
        // what its chip says and the tone of the chip
        security_types: {
            apikey:     {type_name: 'API key',           chip: 'API key',      tone: 'apikey'},
            basic_auth: {type_name: 'Basic Auth',        chip: 'Basic Auth',   tone: 'basic-auth'},
            mtls:       {type_name: 'mTLS',              chip: 'mTLS',         tone: 'mtls'},
            ntlm:       {type_name: 'NTLM',              chip: 'NTLM',         tone: 'ntlm'},
            oauth:      {type_name: 'Bearer token',      chip: 'Bearer token', tone: 'bearer-token'},
            spnego:     {type_name: 'Kerberos (SPNEGO)', chip: 'Kerberos',     tone: 'kerberos'},
            wss:        {type_name: 'WS-Security',       chip: 'WS-Security',  tone: 'wss'}
        }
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

    /* The type of the security definition an option stands for and the name it is shown with,
       or null for an option that is not a security definition */
    var security_of = function(option) {
        var config = select.native.config;
        var separator_idx = option.value.indexOf(config.security_separator);

        if (separator_idx === -1) {
            return null;
        }

        var type = option.value.substring(0, separator_idx);

        if (!Object.prototype.hasOwnProperty.call(config.security_types, type)) {
            return null;
        }

        // The text names the type before the definition, which the chip names instead
        var name = option.text;
        var type_prefix = config.security_types[type].type_name + config.security_separator;

        if (name.indexOf(type_prefix) === 0) {
            name = name.substring(type_prefix.length);
        }

        var out = {type: type, name: name};
        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    var make_chip = function(type) {
        var config = select.native.config;
        var security_type = config.security_types[type];

        var out = document.createElement('span');
        out.className = config.chip_class + ' ' + config.chip_class + '-' + security_type.tone;
        out.textContent = security_type.chip;

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* An item's value is the index of its option, which tells apart options of one value in two groups */
    var item_of = function(option) {
        var config = select.native.config;
        var security = security_of(option);
        var label = label_of(option);
        var chip = null;

        if (security !== null) {
            chip = security.type;
            label = security.name;
        }

        var out = {
            value: String(option.index),
            label: label,
            muted: option.value === config.empty_value,
            chip: chip,
            detail: option.getAttribute(config.detail_attribute)
        };

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A row has the chip of its security definition's type before its text, and its detail dimmed after it */
    var decorate_row = function(row, text_span, item) {
        var config = select.native.config;

        if (item.chip !== null) {
            var chip = make_chip(item.chip);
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

    /* The chip of a security definition's type stands in the input, before the definition's name,
       and a null type takes the chip away */
    var show_chip = function(input, type) {
        var config = select.native.config;
        var host = input.parentNode;
        var existing = host.querySelector('.' + config.chip_class);

        if (existing !== null) {
            host.removeChild(existing);
        }

        input.classList.toggle(config.chipped_class, type !== null);

        if (type !== null) {
            var chip = make_chip(type);
            host.appendChild(chip);
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A tabbed select's type input has the type of the picked option */
    var refresh_type = function(element) {
        var config = select.native.config;
        var type_input = document.getElementById(element.id + config.type_input_suffix);
        var type = config.empty_type;

        if (element.selectedIndex !== -1) {
            var picked_type = element.options[element.selectedIndex].getAttribute(config.type_attribute);

            if (picked_type !== null) {
                type = picked_type;
            }
        }

        type_input.value = type;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The input shows the element's picked option as its text, and the empty choice
       as its placeholder in the placeholder's muted ink, until the focus clears it */
    var refresh = function(element) {
        var config = select.native.config;
        var input = select.native.trigger_of(element);
        var is_picked = element.selectedIndex !== -1 && element.value !== config.empty_value;
        var label = config.empty_label;
        var chip = null;

        if (element.selectedIndex !== -1) {
            var option = element.options[element.selectedIndex];
            var security = security_of(option);

            label = label_of(option);

            if (security !== null) {
                chip = security.type;
                label = security.name;
            }
        }

        if (is_picked) {
            input.value = label;
            input.placeholder = '';
            show_chip(input, chip);
        }
        else {
            input.value = '';
            input.placeholder = label;
            show_chip(input, null);
        }

        input.classList.toggle(config.picked_class, is_picked);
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
                on_pick: function(tab_idx) {
                    state.active_tab = tab_idx;
                    open_menu(element, input, options, filter, state);
                }
            },

            // The tab names the group, so the group has no header of its own
            groups: [{group: '', items: active_group.items}]
        };

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* Opens the menu narrowed by the filter, rebuilt on every keystroke */
    var open_menu = function(element, input, options, filter, state) {
        var groups = groups_of(element);
        var tabs = null;

        if (is_tabbed(element)) {
            var tabbed = tabs_of(element, input, options, filter, state, groups);
            tabs = tabbed.tabs;
            groups = tabbed.groups;
        }

        select.show_menu({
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
            with_filter: false,
            on_close: null,
            tabs: tabs,
            decorate_row: decorate_row
        });

        // A filter that nothing matches opens no menu
        var menu = document.getElementById(select.menuId);

        if (menu === null) {
            return;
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

        var input = document.createElement('input');
        input.type = 'text';
        input.className = config.input_class;
        input.id = element.id + config.trigger_id_suffix;
        input.autocomplete = 'off';
        input.spellcheck = false;

        host.appendChild(input);

        // The input shows either the picked option or a filter that is being typed,
        // and only the latter narrows the menu
        var is_filtering = false;

        // The tab the menu of a tabbed select stands on, chosen anew each time the input gets the focus
        var state = {active_tab: null};

        var current_filter = function() {
            if (is_filtering) {
                return input.value;
            }

            return '';
        };

        var start_filter = function() {
            is_filtering = true;
            input.classList.remove(config.picked_class);
            show_chip(input, null);
            open_menu(element, input, options, input.value, state);
        };

        // The focus opens the whole menu, with the picked option in the input
        // and the empty choice's placeholder cleared ..
        input.addEventListener('focus', function() {
            is_filtering = false;
            input.placeholder = '';
            open_menu(element, input, options, '', state);
        });

        // .. a click into the input after a pick opens the menu again ..
        input.addEventListener('click', function() {
            if (select.activeAnchor() !== input) {
                input.placeholder = '';
                open_menu(element, input, options, current_filter(), state);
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

            open_menu(element, input, options, current_filter(), state);
        });

        // .. and leaving the input puts the menu away and shows the picked option again.
        input.addEventListener('blur', function() {
            if (select.activeAnchor() === input) {
                select.hide_menu();
            }

            is_filtering = false;
            state.active_tab = null;
            refresh(element);
        });

        element.classList.add(config.source_class);
        element.parentNode.insertBefore(host, element.nextSibling);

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
