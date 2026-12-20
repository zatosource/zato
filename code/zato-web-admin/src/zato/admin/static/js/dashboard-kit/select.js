
// Dashboard kit - the dropdown menu behind the selects. The menu look is
// shared/dropdown-menu.css. Where the menu is placed and how the document drives it
// is in select-placement.js, and the select with its trigger is in select-trigger.js,
// both loaded after this file.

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

            if (config.decorate_row !== null) {
                config.decorate_row(row, text_span, item);
            }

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

    /* A menu with tabs has them as chips in a header above its rows, over its filter box,
       and its rows scroll in a container of their own under the header's edge */
    var tabbed_menu_class = 'zato-dropdown-menu-tabbed';
    var tabs_header_class = 'zato-dropdown-tabs-header';
    var tabs_class = 'zato-dropdown-tabs';
    var tab_class = 'dashboard-select-chip zato-dropdown-tab';
    var active_tab_class = 'dashboard-select-chip zato-dropdown-tab zato-dropdown-tab-active';
    var filter_class = 'dashboard-select-filter';
    var scroll_class = 'zato-dropdown-scroll';
    var empty_class = 'zato-dropdown-empty';

    ns.select.scrollClass = scroll_class;

    // ////////////////////////////////////////////////////////////////////////

    var make_tab = function(config, tab_idx) {
        var tabs = config.tabs;
        var tab = document.createElement('div');
        tab.className = tab_class;
        tab.textContent = tabs.labels[tab_idx];

        if (tab_idx === tabs.active) {
            tab.className = active_tab_class;
        }

        tab.onclick = function() {
            tabs.on_pick(tab_idx, config.filter);
        };

        return tab;
    };

    // ////////////////////////////////////////////////////////////////////////

    var make_tabs = function(config) {
        var bar = document.createElement('div');
        bar.className = tabs_class;

        for (var tab_idx = 0; tab_idx < config.tabs.labels.length; tab_idx++) {
            var tab = make_tab(config, tab_idx);
            bar.appendChild(tab);
        }

        return bar;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The filter box takes the focus with the caret after the text it already has */
    var focus_filter = function(menu) {
        var filter_input = menu.querySelector('.' + filter_class);
        var text_length = filter_input.value.length;

        filter_input.focus();
        filter_input.setSelectionRange(text_length, text_length);
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The element whose rows scroll - the container of the rows in a menu with tabs,
       and the menu itself in any other */
    var scroller_of = function(menu) {
        var out = menu.querySelector('.' + scroll_class);

        if (out === null) {
            out = menu;
        }

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The menu sizes itself to its widest row, but a vertical scrollbar then eats
       into that width from the inside - the widest row overflows into the padding
       and its checkmark drifts off the common edge - so the menu grows by the
       scrollbar's own width and every row keeps the full width it asked for */
    var fit_width = function(menu) {
        menu.style.width = '';

        var scroller = scroller_of(menu);
        var scrollbar_width = scroller.offsetWidth - scroller.clientWidth;

        if (scrollbar_width > 0) {
            menu.style.width = (menu.offsetWidth + scrollbar_width) + 'px';
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* Puts the filter box, the tabs and the rows into the menu. The rows are in a container
       of their own so they can be redrawn in place - after a keystroke of the filter box
       and after every toggling pick - while the menu itself stays up. */
    var fill_menu = function(menu, config, rows) {
        var has_tabs = config.tabs !== null;
        var rows_host = document.createElement('div');

        // A tab with nothing to show names the absence
        var show_rows = function(new_rows) {
            rows_host.textContent = '';

            if (new_rows !== null) {
                rows_host.appendChild(new_rows);
            }
            else if (has_tabs) {
                var empty_row = document.createElement('div');
                empty_row.className = empty_class;
                empty_row.textContent = config.tabs.empty_label;
                rows_host.appendChild(empty_row);
            }
        };

        config.rerender = function() {
            show_rows(ns.select.build_rows(config));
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

        // The filter box and the tabs of a menu with tabs stand in its header
        var header = menu;

        if (has_tabs) {
            header = document.createElement('div');
            header.className = tabs_header_class;
            menu.appendChild(header);
        }

        if (has_tabs) {
            rows_host.className = scroll_class;
            header.appendChild(make_tabs(config));
        }

        if (config.with_filter) {
            var filter_input = document.createElement('input');
            filter_input.type = 'text';
            filter_input.className = filter_class;
            filter_input.placeholder = 'Filter ..';
            filter_input.autocomplete = 'off';
            filter_input.spellcheck = false;
            filter_input.value = config.filter;

            filter_input.oninput = function() {
                config.filter = filter_input.value;
                config.rerender();

                // A narrowed list has its first row ready for Enter
                var first_row = rows_host.querySelector('.zato-dropdown-item');

                if (config.filter !== '' && first_row !== null) {
                    first_row.classList.add(active_row_class);
                }
            };

            header.appendChild(filter_input);
        }

        menu.appendChild(rows_host);
        show_rows(rows);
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
         on_close:    optional callback(), fired once when the menu goes away
         tabs:        null, or {labels, active, empty_label, on_pick} - tabs above the rows,
                      on_pick(tab_idx, filter) called on a click on a tab with the filter typed so far
         decorate_row: null, or function(row, text_span, item) adding to a row of the select flavour */
    ns.select.show_menu = function(config) {

        ns.select.hide_menu();

        var rows = ns.select.build_rows(config);
        var has_tabs = config.tabs !== null;

        if (rows === null && !config.with_filter && !has_tabs) {
            return;
        }

        var menu = document.createElement('div');
        menu.className = 'zato-dropdown-menu';
        menu.id = menu_id;

        if (has_tabs) {
            menu.className = 'zato-dropdown-menu ' + tabbed_menu_class;
        }

        fill_menu(menu, config, rows);

        // Position below the anchor element, never narrower than the anchor itself
        var anchorWidth = config.anchor.getBoundingClientRect().width;
        menu.style.position = 'fixed';
        menu.style.minWidth = anchorWidth + 'px';
        ns.select.placeMenu(menu, config.anchor);

        document.body.appendChild(menu);
        fit_width(menu);

        active_anchor = config.anchor;

        // Whoever opened the menu may ask to hear about it closing
        if (config.on_close) {
            active_on_close = config.on_close;
        }
        else {
            active_on_close = null;
        }

        if (config.with_filter) {
            focus_filter(menu);
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* Redraws the open menu of the anchor in place, so that a keystroke or a pick of a tab
       neither takes the menu down nor makes it narrower, and a menu with tabs keeps its height too.
       Without an open menu of the anchor, the menu opens as in show_menu. */
    ns.select.refill_menu = function(config) {
        var menu = document.getElementById(menu_id);

        if (menu === null) {
            ns.select.show_menu(config);
            return;
        }

        if (active_anchor !== config.anchor) {
            ns.select.show_menu(config);
            return;
        }

        var rows = ns.select.build_rows(config);

        // A menu that show_menu would not open goes away
        if (rows === null && !config.with_filter && config.tabs === null) {
            ns.select.hide_menu();
            return;
        }

        var width = menu.offsetWidth;
        var height = menu.offsetHeight;

        menu.textContent = '';
        fill_menu(menu, config, rows);
        fit_width(menu);

        if (menu.offsetWidth < width) {
            menu.style.width = width + 'px';
        }

        if (config.tabs !== null) {
            menu.style.minHeight = height + 'px';
        }

        if (config.with_filter) {
            focus_filter(menu);
        }
    };

    // ////////////////////////////////////////////////////////////////////////
})();
