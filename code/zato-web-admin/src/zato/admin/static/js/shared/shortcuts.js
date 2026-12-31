// ////////////////////////////////////////////////////////////////////////
// Keyboard shortcuts - the list of the shortcuts of a page, opened from the header
// ////////////////////////////////////////////////////////////////////////

(function($) {

$.namespace('zato.shortcuts');

var shortcuts = $.fn.zato.shortcuts;

// ////////////////////////////////////////////////////////////////////////

shortcuts.config = {
    buttonId: 'shortcuts-button',

    // The shortcuts of every page
    common: {title: null, shortcuts: [{keys: ['Ctrl-,'], label: 'Command palette'}]},

    // The keyboard events of the keys, by their names in the list
    keys: {
        'Ctrl-,': {key: ',', ctrlKey: true},
        'Space': {key: ' '},
        'Left': {key: 'ArrowLeft'},
        'Right': {key: 'ArrowRight'},
        'Up': {key: 'ArrowUp'},
        'Down': {key: 'ArrowDown'},
        'Home': {key: 'Home'},
        'End': {key: 'End'},
        'Esc': {key: 'Escape'},
        'T': {key: 't'}
    },

    tip: {
        trigger: 'click',
        placement: 'bottom-end',
        theme: 'shortcuts',
        arrow: false,
        interactive: true,
        maxWidth: 'none',
        zIndex: 100001,
        duration: [140, 90]
    }
};

// ////////////////////////////////////////////////////////////////////////

// The groups that the scripts of the page added, and the tooltip with the list
shortcuts.state = {groups: [], tip: null};

// ////////////////////////////////////////////////////////////////////////

// Adds groups of shortcuts, each of which is {title, shortcuts: [{keys, label}]}, with a null title for a group without one.
// Each of the keys of one shortcut has the same effect.
shortcuts.add = function(groups) {
    shortcuts.state.groups = shortcuts.state.groups.concat(groups);
};

// ////////////////////////////////////////////////////////////////////////

shortcuts.createElement = function(tagName, className, text) {
    var out = document.createElement(tagName);
    out.className = className;
    out.textContent = text;

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Closes the list and presses the key in the page
shortcuts.press = function(name) {
    var options = Object.assign({bubbles: true, cancelable: true}, shortcuts.config.keys[name]);
    var press = new KeyboardEvent('keydown', options);

    shortcuts.state.tip.hide();
    document.activeElement.blur();
    document.body.dispatchEvent(press);
};

// ////////////////////////////////////////////////////////////////////////

shortcuts.createRow = function(shortcut) {
    var out = shortcuts.createElement('button', 'shortcuts-row', '');
    out.type = 'button';
    out.addEventListener('click', function() {
        shortcuts.press(shortcut.keys[0]);
    });

    var keys = shortcuts.createElement('span', 'shortcuts-keys', '');

    shortcut.keys.forEach(function(key) {
        var cap = shortcuts.createElement('kbd', 'shortcuts-key', key);
        keys.appendChild(cap);
    });

    var label = shortcuts.createElement('span', 'shortcuts-label', shortcut.label);

    out.appendChild(keys);
    out.appendChild(label);

    return out;
};

// ////////////////////////////////////////////////////////////////////////

shortcuts.createContent = function() {
    var out = shortcuts.createElement('div', 'shortcuts-list', '');
    var groups = [shortcuts.config.common].concat(shortcuts.state.groups);

    groups.forEach(function(group) {
        if (group.title !== null) {
            var title = shortcuts.createElement('div', 'shortcuts-title', group.title);
            out.appendChild(title);
        }

        group.shortcuts.forEach(function(shortcut) {
            var row = shortcuts.createRow(shortcut);
            out.appendChild(row);
        });
    });

    return out;
};

// ////////////////////////////////////////////////////////////////////////

shortcuts.start = function() {
    var button = document.getElementById(shortcuts.config.buttonId);

    // A page without the header has no button
    if (button === null) {
        return;
    }

    var options = Object.assign({}, shortcuts.config.tip, {
        appendTo: document.body,
        onShow: function(tip) {
            var content = shortcuts.createContent();
            tip.setContent(content);
        }
    });
    shortcuts.state.tip = tippy(button, options);

    // The button does not keep the focus after a press of the pointer, so the space bar remains a shortcut of the page
    button.addEventListener('click', function(event) {
        if (event.detail !== 0) {
            button.blur();
        }
    });

    // Capturing, so that Escape closes the list before it does anything else in the page
    window.addEventListener('keydown', function(event) {
        if (event.key !== 'Escape') {
            return;
        }

        if (shortcuts.state.tip.state.isVisible) {
            event.preventDefault();
            event.stopPropagation();
            shortcuts.state.tip.hide();
        }
    }, true);
};

document.addEventListener('DOMContentLoaded', shortcuts.start);

// ////////////////////////////////////////////////////////////////////////

})(jQuery);
