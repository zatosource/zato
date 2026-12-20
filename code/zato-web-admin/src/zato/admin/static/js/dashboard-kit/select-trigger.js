
// Dashboard kit - the select, a trigger showing what is picked with the kit's menu underneath
// picking it. Loaded after dashboard-kit/select.js, which contains the menu.

(function() {
    var ns = $.fn.zato.dashboard_kit;

    /* How many items a select contains before its menu grows a filter box */
    var filter_threshold = 8;

    ns.select.filterThreshold = filter_threshold;

    /* What the All row of a multi-select has as its value - no real item
       has an empty one */
    var all_value = '';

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
            if (document.getElementById(ns.select.menuId)) {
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
                on_close: config.on_close,
                tabs: null,
                decorate_row: null
            });

            // The trigger wears its open look until hide_menu takes it back
            trigger.classList.add(ns.select.openClass);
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

                if (ns.select.activeAnchor() === trigger) {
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
