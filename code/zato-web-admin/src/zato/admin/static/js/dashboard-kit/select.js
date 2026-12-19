
// Dashboard kit - the select and the dropdown menu behind it. The menu look is
// shared/dropdown-menu.css, the trigger wears whatever classes its page hands it.
// Where the menu is placed and how the document drives it is in select-placement.js,
// loaded after this file.

(function() {
    var ns = $.fn.zato.dashboard_kit;
    ns.select = {};

    /* The one menu open at a time, whoever opened it, and what it hangs off -
       a click into the anchor is part of using the menu, not a click away from it */
    var menu_id = 'dashboard-select-menu-active';
    var active_anchor = null;

    ns.select.menuId = menu_id;

    ns.select.activeAnchor = function() {
        var out = active_anchor;
        return out;
    };

    /* What to tell whoever opened the current menu once it goes away - optional,
       registered by show_menu and fired exactly once by hide_menu, so a page that
       reloads on its filters can apply several toggles in one visit to the menu */
    var active_on_close = null;

    /* How many items a select contains before its menu grows a filter box */
    var filter_threshold = 8;

    /* The class a trigger wears while its menu is up, and the one the keyboard's
       active row has */
    var open_class = 'dashboard-select-trigger-open';
    var active_row_class = 'zato-dropdown-item-active';

    ns.select.openClass = open_class;
    ns.select.activeRowClass = active_row_class;

    /* The classes of the one span of a single-line row, by the style of the row -
       plain ink, or the monospace accent of the suggestion rows' values */
    var text_class_by_style = {
        text: 'zato-dropdown-item-text',
        value: 'zato-dropdown-item-text zato-dropdown-item-value'
    };

    /* What the All row of a multi-select has as its value - no real item
       has an empty one */
    var all_value = '';

    // ////////////////////////////////////////////////////////////////////////

    ns.select.hide_menu = function() {
        var existing = document.getElementById(menu_id);

        if (existing) {
            existing.parentNode.removeChild(existing);
        }

        // Whatever the menu hung off stops saying it is open
        if (active_anchor !== null) {
            active_anchor.classList.remove(open_class);
        }

        active_anchor = null;

        // Whoever asked to hear about the closing hears it once, after the cleanup,
        // so the callback sees the menu already gone
        var on_close = active_on_close;
        active_on_close = null;

        if (on_close) {
            on_close();
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The classes of one text row - a tri-state row wears its state, the included look
       being the picked one and the excluded look its own, and a two-state row only knows picked */
    ns.select.row_class = function(value, config) {
        var out = 'zato-dropdown-item';

        if (config.get_state) {
            var state = config.get_state(value);

            if (state === 'included') {
                out += ' zato-dropdown-item-selected';
            }
            else if (state === 'excluded') {
                out += ' zato-dropdown-item-excluded';
            }
        }
        else if (config.is_picked(value)) {
            out += ' zato-dropdown-item-selected';
        }

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* One row of the menu. item_style 'value_label' draws the value and its label as
       two spans - the suggestion flavour - and 'text' draws one plain span, the select
       flavour, marked when config.is_picked says the value is a picked one. 'value' is
       the select flavour with its one span drawn in the accent of the suggestion values. */
    ns.select.make_item = function(item, config) {
        var row = document.createElement('div');
        row.className = 'zato-dropdown-item';

        if (config.item_style === 'value_label') {
            var value_span = document.createElement('span');
            value_span.className = 'zato-dropdown-item-value';
            value_span.textContent = item.value;
            row.appendChild(value_span);

            var label_span = document.createElement('span');
            label_span.className = 'zato-dropdown-item-label';
            label_span.textContent = item.label;
            row.appendChild(label_span);
        }
        else {
            row.className = ns.select.row_class(item.value, config);
            row.setAttribute('data-value', item.value);

            // A muted row, the empty choice of a form's select, is drawn in plain ink
            // and marked in gray, so it does not read as one of the real options
            var text_style = config.item_style;

            if (item.muted === true) {
                row.classList.add('zato-dropdown-item-muted');
                text_style = 'text';
            }

            var text_span = document.createElement('span');
            text_span.className = text_class_by_style[text_style];
            text_span.textContent = item.label;
            row.appendChild(text_span);

            // A toggling row reserves room for a checkmark after its text - the mark
            // itself appears only while the row is picked
            if (config.toggle_pick) {
                var check_span = document.createElement('span');
                check_span.className = 'zato-dropdown-item-check';
                row.appendChild(check_span);
            }
        }

        row.onclick = function() {

            // A toggling pick leaves the menu up, so several can be picked in one
            // visit, and the marks of the rows are set again in place so every one
            // stays truthful - the pick's own, and the All row's, which stands for
            // no picks at all. The rows themselves stay, so the one under the pointer
            // keeps its hover look ..
            if (config.toggle_pick) {
                config.on_select(item.value);
                config.remark();
            }

            // .. a kept-open pick takes its row along, the suggestion flavour ..
            else if (config.keep_open) {
                config.on_select(item.value);
                row.parentNode.removeChild(row);
            }

            // .. and a plain pick puts the menu away before the pick is told of
            else {
                ns.select.hide_menu();
                config.on_select(item.value);
            }
        };

        return row;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A filter matches the text a row shows - its label, and its value only in the
       rows that draw the value, since elsewhere the value is an internal key */
    ns.select.item_matches = function(item, filter, config) {
        if (item.label.toLowerCase().indexOf(filter) !== -1) {
            return true;
        }

        if (config.item_style === 'value_label') {
            return item.value.toLowerCase().indexOf(filter) !== -1;
        }

        return false;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The rows of the menu - group headers, separators and items - as one fragment,
       so a filter box can swap the rows out without taking the menu itself down.
       Returns null when nothing matches, which is the caller's cue to show nothing. */
    ns.select.build_rows = function(config) {
        var fragment = document.createDocumentFragment();

        var filter = (config.filter || '').trim().toLowerCase();
        var total_items = 0;

        for (var group_idx = 0; group_idx < config.groups.length; group_idx++) {
            var group = config.groups[group_idx];
            var matching_items = [];

            for (var item_idx = 0; item_idx < group.items.length; item_idx++) {
                var item = group.items[item_idx];

                // Skip already-selected values
                if (config.excluded && config.excluded[item.value]) {
                    continue;
                }

                // Apply text filter
                if (filter && !ns.select.item_matches(item, filter, config)) {
                    continue;
                }

                matching_items.push(item);
            }

            if (matching_items.length === 0) {
                continue;
            }

            // Add separator between groups
            if (total_items > 0) {
                var separator = document.createElement('div');
                separator.className = 'zato-dropdown-separator';
                fragment.appendChild(separator);
            }

            // A group of one unnamed group has no header at all
            if (group.group) {
                var header = document.createElement('div');
                header.className = 'zato-dropdown-header';
                header.textContent = group.group;
                fragment.appendChild(header);
            }

            for (var match_idx = 0; match_idx < matching_items.length; match_idx++) {
                fragment.appendChild(ns.select.make_item(matching_items[match_idx], config));
                total_items++;
            }
        }

        if (total_items === 0) {
            return null;
        }

        return fragment;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* Opens the menu under its anchor. config:
         anchor:      the element the menu hangs off
         groups:      [{group, items: [{value, label}]}]
         filter:      text the items are narrowed by before the menu opens
         on_select:   callback(value)
         excluded:    map of values left out, e.g. ones already picked as pills
         keep_open:   a pick removes its row rather than the menu
         toggle_pick: a pick flips its own mark and leaves the menu up
         item_style:  'value_label', 'text' or 'value'
         is_picked:   function(value) saying which rows are marked (item_style 'text' or 'value')
         get_state:   optional function(value) answering 'included', 'excluded' or 'unset' -
                      the tri-state flavour, taking precedence over is_picked for the rows
         with_filter: put a filter box at the top of the menu
         on_close:    optional callback(), fired once when the menu goes away */
    ns.select.show_menu = function(config) {

        ns.select.hide_menu();

        var rows = ns.select.build_rows(config);

        if (rows === null && !config.with_filter) {
            return;
        }

        var menu = document.createElement('div');
        menu.className = 'zato-dropdown-menu';
        menu.id = menu_id;

        /* The rows live in a host of their own so they can be redrawn in place -
           after a keystroke of the filter box and after every toggling pick -
           while the menu itself stays up */
        var rows_host = document.createElement('div');

        config.rerender = function() {
            var new_rows = ns.select.build_rows(config);
            rows_host.textContent = '';

            if (new_rows !== null) {
                rows_host.appendChild(new_rows);
            }
        };

        // The keyboard's active row stays active whatever mark it now wears
        config.remark = function() {
            var marked_rows = rows_host.querySelectorAll('.zato-dropdown-item');

            for (var row_idx = 0; row_idx < marked_rows.length; row_idx++) {
                var row = marked_rows[row_idx];
                var is_active = row.classList.contains(active_row_class);

                row.className = ns.select.row_class(row.getAttribute('data-value'), config);
                row.classList.toggle(active_row_class, is_active);
            }
        };

        if (config.with_filter) {
            var filter_input = document.createElement('input');
            filter_input.type = 'text';
            filter_input.className = 'dashboard-select-filter';
            filter_input.placeholder = 'Filter ..';

            filter_input.oninput = function() {
                config.filter = filter_input.value;
                config.rerender();

                // A narrowed list has its first row ready for Enter
                var first_row = rows_host.querySelector('.zato-dropdown-item');

                if (config.filter !== '' && first_row !== null) {
                    first_row.classList.add(active_row_class);
                }
            };

            menu.appendChild(filter_input);
        }

        menu.appendChild(rows_host);

        if (rows !== null) {
            rows_host.appendChild(rows);
        }

        // Position below the anchor element, never narrower than the anchor itself
        var anchorWidth = config.anchor.getBoundingClientRect().width;
        menu.style.position = 'fixed';
        menu.style.minWidth = anchorWidth + 'px';
        ns.select.placeMenu(menu, config.anchor);

        document.body.appendChild(menu);

        // The menu sizes itself to its widest row, but a vertical scrollbar then eats
        // into that width from the inside - the widest row overflows into the padding
        // and its checkmark drifts off the common edge - so the menu grows by the
        // scrollbar's own width and every row keeps the full width it asked for
        var scrollbar_width = menu.offsetWidth - menu.clientWidth;

        if (scrollbar_width > 0) {
            menu.style.width = (menu.offsetWidth + scrollbar_width) + 'px';
        }

        active_anchor = config.anchor;

        // Whoever opened the menu may ask to hear about it closing
        if (config.on_close) {
            active_on_close = config.on_close;
        }
        else {
            active_on_close = null;
        }

        if (config.with_filter) {
            menu.querySelector('.dashboard-select-filter').focus();
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* A select - a trigger showing what is picked, the menu underneath picking it. config:
         host:        selector or element the trigger is rendered into
         trigger_cls: the classes the trigger wears - the page's own look, not the kit's
         label:       what the select is called, standing before the value, and an empty
                      string for a select whose label stands outside of it
         groups:      [{group, items: [{value, label}]}]
         value:       the value picked at the start
         on_change:   callback(value), called on picks that change the value
       With multi: true, several values can be picked at once - picks toggle and the menu
       stays up. Then `values` replaces `value`, on_change receives the picked list,
       `empty_label` is what the trigger says when nothing is picked and `many_label`
       the word after the count when more than one is. With all_row: true, the menu
       opens with an All row at the top, named by `empty_label` - picking it lets every
       other pick go.
       An optional `on_close` is fired once when the menu goes away, which is where
       a page that reloads on its filters applies what was toggled in one visit.
       With tri_state: true on top of multi, every item has one of three states and
       a click cycles it - unset to included to excluded and back to unset. The excluded
       picks start out as `excluded_values`, on_change receives (included, excluded),
       and a trigger whose picks amount to everything-but reads `except_label` and the
       count or the one excluded item's own label. `except_value_labels` maps a value
       to how its label reads inside that phrase - a label whose casing changes
       mid-sentence names its own form there and every other value keeps its label.
       Picks of both kinds at once read by the includes with the excluded ones
       counted after them, `excluded_label` being the word after that count.
       Returns {set_groups, fit_width} plus {get_value, set_value} or {get_values, set_values},
       and a tri-state select adds {get_excluded, set_excluded}. */
    ns.select.create = function(config) {
        var host = $(config.host)[0];
        var groups = config.groups;
        var multi = config.multi === true;
        var tri_state = config.tri_state === true;
        var all_row = config.all_row === true;

        var current_value = config.value;
        var current_values = config.values;

        // Only a tri-state select has excluded picks of its own
        var current_excluded = [];

        if (tri_state) {
            current_excluded = config.excluded_values;
        }

        // The trigger has no look of the kit's own - dashboard-select-trigger is
        // layout alone and everything visible about it comes from the caller
        var trigger = document.createElement('span');
        trigger.className = 'dashboard-select-trigger ' + config.trigger_cls;

        if (config.label !== '') {
            var label_span = document.createElement('span');
            label_span.className = 'dashboard-select-label';
            label_span.textContent = config.label;
            trigger.appendChild(label_span);
        }

        var value_span = document.createElement('span');
        value_span.className = 'dashboard-select-value';
        trigger.appendChild(value_span);

        // The chevron is drawn by the stylesheet, not a glyph, so it can turn over
        var chevron = document.createElement('span');
        chevron.className = 'dashboard-select-chevron';
        trigger.appendChild(chevron);

        host.appendChild(trigger);

        /* What the trigger shows is the picked item's own label, found by its value */
        var label_of = function(value) {
            for (var group_idx = 0; group_idx < groups.length; group_idx++) {
                var items = groups[group_idx].items;

                for (var item_idx = 0; item_idx < items.length; item_idx++) {
                    if (items[item_idx].value === value) {
                        return items[item_idx].label;
                    }
                }
            }

            return value;
        };

        /* How one value's label reads inside the "All except .." phrase - its own
           mid-sentence form when the caller named one, its regular label otherwise */
        var except_label_of = function(value) {
            if (value in config.except_value_labels) {
                return config.except_value_labels[value];
            }

            return label_of(value);
        };

        var item_count = function() {
            var count = 0;

            for (var group_idx = 0; group_idx < groups.length; group_idx++) {
                count += groups[group_idx].items.length;
            }

            return count;
        };

        var is_picked = function(value) {
            if (multi) {

                // The All row stands for no picks at all, so it is the one
                // marked while the list is empty
                if (value === all_value) {
                    return current_values.length === 0 && current_excluded.length === 0;
                }

                return current_values.indexOf(value) !== -1;
            }

            return value === current_value;
        };

        /* Which of the three states one row is in - the All row reads as included
           while there are no picks of either kind, standing for everything */
        var get_state = function(value) {
            if (value === all_value) {
                if (current_values.length === 0 && current_excluded.length === 0) {
                    return 'included';
                }

                return 'unset';
            }

            if (current_values.indexOf(value) !== -1) {
                return 'included';
            }

            if (current_excluded.indexOf(value) !== -1) {
                return 'excluded';
            }

            return 'unset';
        };

        var apply = function() {
            if (!multi) {
                value_span.textContent = label_of(current_value);
                return;
            }

            // A trigger whose picks amount to everything-but wears the excluding face
            var is_excluding = tri_state && current_values.length === 0 && current_excluded.length > 0;

            value_span.classList.toggle('dashboard-select-value-excluding', is_excluding);

            // Everything-but names the one value cut out or counts several of them ..
            if (is_excluding) {
                if (current_excluded.length === 1) {
                    value_span.textContent = config.except_label + ' ' + except_label_of(current_excluded[0]);
                }
                else {
                    value_span.textContent = config.except_label + ' ' + current_excluded.length;
                }

                return;
            }

            // .. nothing picked is everything on offer, one pick is named, more are counted.
            if (current_values.length === 0) {
                value_span.textContent = config.empty_label;
            }
            else if (current_values.length === 1) {
                value_span.textContent = label_of(current_values[0]);
            }
            else {
                value_span.textContent = current_values.length + ' ' + config.many_label;
            }

            // Picks of both kinds at once read by the includes with the excluded
            // ones counted after them, so neither kind goes unsaid
            if (tri_state && current_excluded.length > 0) {
                value_span.textContent += ', ' + current_excluded.length + ' ' + config.excluded_label;
            }
        };

        var pick = function(value) {
            if (multi) {

                // Picking All is picking nothing - every other pick of either kind is let go
                if (value === all_value) {
                    current_values = [];
                    current_excluded = [];
                }
                else if (tri_state) {

                    // The cycle - an unset pick is included, an included one turns
                    // excluded and an excluded one is let go back to unset
                    var included_idx = current_values.indexOf(value);
                    var excluded_idx = current_excluded.indexOf(value);

                    if (included_idx !== -1) {
                        current_values.splice(included_idx, 1);
                        current_excluded.push(value);
                    }
                    else if (excluded_idx !== -1) {
                        current_excluded.splice(excluded_idx, 1);
                    }
                    else {
                        current_values.push(value);
                    }
                }
                else {
                    var value_idx = current_values.indexOf(value);

                    if (value_idx === -1) {
                        current_values.push(value);
                    }
                    else {
                        current_values.splice(value_idx, 1);
                    }
                }

                apply();

                // The caller gets copies - what it does with the lists is its own affair
                if (tri_state) {
                    config.on_change(current_values.slice(), current_excluded.slice());
                }
                else {
                    config.on_change(current_values.slice());
                }

                return;
            }

            // Picking what is already picked is not a change
            if (value === current_value) {
                return;
            }

            current_value = value;
            apply();

            config.on_change(value);
        };

        trigger.onclick = function() {
            // The trigger is also how an open menu is put away
            if (document.getElementById(menu_id)) {
                ns.select.hide_menu();
                return;
            }

            // A multi-select's menu may open with an All row of its own at the top,
            // the one pick that stands for no picks at all
            var menu_groups = groups;

            if (all_row) {
                var all_group = {group: '', items: [{value: all_value, label: config.empty_label}]};
                menu_groups = [all_group].concat(groups);
            }

            ns.select.show_menu({
                anchor: trigger,
                groups: menu_groups,
                filter: '',
                on_select: pick,
                excluded: null,
                keep_open: false,
                toggle_pick: multi,
                item_style: 'text',
                is_picked: is_picked,
                get_state: tri_state ? get_state : null,
                with_filter: item_count() > filter_threshold,
                on_close: config.on_close
            });

            // The trigger wears its open look until hide_menu takes it back
            trigger.classList.add(open_class);
        };

        apply();

        var out = {
            set_groups: function(new_groups) {
                groups = new_groups;
                apply();
            },

            /* The trigger takes the width of the widest value it can show - nothing picked,
               any one item, or the count of every item - so no pick ever resizes it.
               A trigger off screen measures nothing, so this is called once it is shown. */
            fit_width: function() {
                var texts = [config.empty_label];

                for (var group_idx = 0; group_idx < groups.length; group_idx++) {
                    var items = groups[group_idx].items;

                    for (var item_idx = 0; item_idx < items.length; item_idx++) {
                        texts.push(items[item_idx].label);
                    }
                }

                if (multi) {
                    texts.push(item_count() + ' ' + config.many_label);
                }

                trigger.style.width = '';

                var widest = 0;

                for (var text_idx = 0; text_idx < texts.length; text_idx++) {
                    value_span.textContent = texts[text_idx];
                    widest = Math.max(widest, trigger.offsetWidth);
                }

                apply();
                trigger.style.width = widest + 'px';
            },

            /* A disabled select stands aside - its menu, if up, goes away with it and
               its value says why there is nothing to pick, coming back on re-enabling */
            set_enabled: function(flag) {
                trigger.classList.toggle('dashboard-select-trigger-disabled', !flag);

                if (flag) {
                    apply();
                    return;
                }

                if (config.disabled_label !== undefined) {
                    value_span.textContent = config.disabled_label;
                }

                if (active_anchor === trigger) {
                    ns.select.hide_menu();
                }
            }
        };

        if (multi) {
            out.get_values = function() {
                return current_values.slice();
            };
            out.set_values = function(values) {
                current_values = values.slice();
                apply();
            };
        }

        // Only a tri-state select has excluded picks to hand out and take in
        if (tri_state) {
            out.get_excluded = function() {
                return current_excluded.slice();
            };
            out.set_excluded = function(values) {
                current_excluded = values.slice();
                apply();
            };
        }
        else {
            out.get_value = function() {
                return current_value;
            };
            out.set_value = function(value) {
                current_value = value;
                apply();
            };
        }

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////
})();
