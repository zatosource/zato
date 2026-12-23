
// Command palette - opened with Ctrl and the comma key, it finds entries of the top menu
// when its text starts with the command prefix, and both these entries and objects otherwise.

(function($) {

$.namespace('zato.commandPalette');

var commandPalette = $.fn.zato.commandPalette;

commandPalette.config = {
    objectsURL: '/zato/command-palette/objects/',
    commandPrefix: '>',
    shortcutKey: ',',
    maxRows: 200,
    menuSelector: '.pure-css-nav a.menu-link[data-command]',
    commandSeparator: ': ',
    commandGroupFamilies: {
        'AI': 'ai',
        'Channels': 'channel',
        'Chat': 'messaging',
        'Cloud': 'cloud',
        'E-mail': 'messaging',
        'File transfer': 'file',
        'Links': 'links',
        'Monitoring': 'monitoring',
        'NoSQL': 'data',
        'Outgoing': 'outgoing',
        'Pub/sub': 'pubsub',
        'Scheduler': 'scheduler',
        'Search': 'data',
        'Security': 'security',
        'Services': 'service',
        'System': 'system',
        'Vendors': 'vendor'
    },
    familyOrder: [
        'service', 'ai', 'security', 'channel', 'outgoing', 'data', 'file', 'messaging', 'cloud', 'vendor', 'pubsub',
        'scheduler', 'monitoring', 'system', 'links'
    ],
    noCommandsText: 'No commands',
    noResultsText: 'No results',
    loadingText: 'Loading',
    errorText: 'Objects could not be loaded'
};

// The elements and the data of an open palette, null while it is closed
commandPalette.state = null;

// ////////////////////////////////////////////////////////////////////////

// Every separator becomes a space, one for one, so positions in the result match positions in the input
commandPalette.normalize = function(text) {
    return text.toLowerCase().replace(/[-_.:\/]/g, ' ');
};

// ////////////////////////////////////////////////////////////////////////

// Returns null if the name does not contain all the terms, otherwise the ranges that matched
commandPalette.match = function(name, query) {

    var normalizedName = commandPalette.normalize(name);
    var normalizedQuery = commandPalette.normalize(query).trim();
    var terms = normalizedQuery.split(/\s+/);

    var out = [];

    for (var termIndex = 0; termIndex < terms.length; termIndex++) {
        var term = terms[termIndex];
        var position = (' ' + normalizedName).indexOf(' ' + term);

        if (position === -1) {
            position = normalizedName.indexOf(term);
        }

        if (position === -1) {
            return null;
        }

        out.push([position, position + term.length]);
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Families keep their configured order, chips and then labels are alphabetical within them
commandPalette.compare = function(first, second) {

    var familyOrder = commandPalette.config.familyOrder;
    var familyDifference = familyOrder.indexOf(first.entry.family) - familyOrder.indexOf(second.entry.family);

    if (familyDifference !== 0) {
        return familyDifference;
    }

    var chipDifference = first.entry.chip.localeCompare(second.entry.chip);

    if (chipDifference !== 0) {
        return chipDifference;
    }

    var firstLabel = first.entry.name.slice(first.entry.labelStart);
    var secondLabel = second.entry.name.slice(second.entry.labelStart);

    var out = firstLabel.localeCompare(secondLabel);
    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Entries that match the query, in the order in which they are listed
commandPalette.filter = function(entries, query) {

    var out = [];
    var hasQuery = query.trim() !== '';

    for (var entryIndex = 0; entryIndex < entries.length; entryIndex++) {
        var entry = entries[entryIndex];
        var ranges = [];

        if (hasQuery) {
            ranges = commandPalette.match(entry.name, query);
        }

        if (ranges !== null) {
            out.push({entry: entry, ranges: ranges});
        }
    }

    out.sort(commandPalette.compare);

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// The entries of the top menu, as it is rendered in this page
commandPalette.getCommands = function() {

    var out = [];
    var links = document.querySelectorAll(commandPalette.config.menuSelector);

    for (var linkIndex = 0; linkIndex < links.length; linkIndex++) {
        var link = links[linkIndex];
        var name = link.getAttribute('data-command');

        var separator = commandPalette.config.commandSeparator;
        var separatorStart = name.indexOf(separator);
        var group = name.slice(0, separatorStart);

        out.push({
            name: name,
            labelStart: separatorStart + separator.length,
            chip: group,
            family: commandPalette.config.commandGroupFamilies[group],
            link: link
        });
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.buildName = function(name, ranges) {

    var element = document.createElement('span');
    element.className = 'command-palette-name';

    // Which characters of the name are to be highlighted
    var isMatched = new Array(name.length).fill(false);

    for (var rangeIndex = 0; rangeIndex < ranges.length; rangeIndex++) {
        var range = ranges[rangeIndex];
        isMatched.fill(true, range[0], range[1]);
    }

    var start = 0;

    while (start < name.length) {
        var end = start + 1;

        while (end < name.length && isMatched[end] === isMatched[start]) {
            end++;
        }

        var segment = document.createElement('span');
        segment.textContent = name.slice(start, end);

        if (isMatched[start]) {
            segment.className = 'command-palette-match';
        }

        element.appendChild(segment);
        start = end;
    }

    return element;
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.buildRow = function(result, rowIndex) {

    var entry = result.entry;

    var row = document.createElement('div');
    row.className = 'command-palette-row';
    row.setAttribute('data-index', rowIndex);

    var chip = document.createElement('span');
    chip.className = 'dashboard-select-chip command-palette-chip-' + entry.family;
    chip.textContent = entry.chip;
    row.appendChild(chip);

    // The chip shows the part of the name before the label, so the matched ranges move with the label
    var labelRanges = [];

    for (var rangeIndex = 0; rangeIndex < result.ranges.length; rangeIndex++) {
        var range = result.ranges[rangeIndex];
        var rangeStart = Math.max(0, range[0] - entry.labelStart);
        var rangeEnd = Math.max(0, range[1] - entry.labelStart);
        labelRanges.push([rangeStart, rangeEnd]);
    }

    var label = entry.name.slice(entry.labelStart);
    var name = commandPalette.buildName(label, labelRanges);
    row.appendChild(name);

    return row;
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.showMessage = function(text) {

    var message = document.createElement('div');
    message.className = 'command-palette-message';
    message.textContent = text;

    commandPalette.state.results.appendChild(message);
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.select = function(rowIndex) {

    var state = commandPalette.state;
    var rows = state.results.querySelectorAll('.command-palette-row');

    if (rows.length === 0) {
        return;
    }

    // The selection wraps around both ends of the list
    state.selected = (rowIndex + rows.length) % rows.length;

    for (var index = 0; index < rows.length; index++) {
        rows[index].classList.toggle('command-palette-row-selected', index === state.selected);
    }

    rows[state.selected].scrollIntoView({block: 'nearest'});
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.render = function() {

    var config = commandPalette.config;
    var state = commandPalette.state;
    var text = state.input.value;

    state.results.textContent = '';
    state.shown = [];

    var isCommandMode = text.startsWith(config.commandPrefix);

    if (isCommandMode) {
        var commandQuery = text.slice(config.commandPrefix.length);
        state.shown = commandPalette.filter(commandPalette.getCommands(), commandQuery);

        if (state.shown.length === 0) {
            commandPalette.showMessage(config.noCommandsText);
        }
    }
    else {
        if (text.trim() === '') {
            return;
        }

        // Menu entries are available at once, objects join them when they arrive
        var entries = commandPalette.getCommands();

        if (state.objects !== null) {
            entries = entries.concat(state.objects);
        }

        var matched = commandPalette.filter(entries, text);
        state.shown = matched.slice(0, config.maxRows);

        if (state.loadFailed) {
            commandPalette.showMessage(config.errorText);
        }
        else if (state.objects === null) {
            commandPalette.showMessage(config.loadingText);
        }
        else if (state.shown.length === 0) {
            commandPalette.showMessage(config.noResultsText);
        }
    }

    // Rows go above the message about objects
    var message = state.results.firstChild;

    for (var rowIndex = 0; rowIndex < state.shown.length; rowIndex++) {
        var row = commandPalette.buildRow(state.shown[rowIndex], rowIndex);
        state.results.insertBefore(row, message);
    }

    state.results.scrollTop = 0;
    commandPalette.select(0);
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.loadObjects = function() {

    // The palette may be closed or reopened before the response arrives
    var state = commandPalette.state;

    $.ajax({
        url: commandPalette.config.objectsURL,
        type: 'GET',
        dataType: 'json',

        success: function(data) {

            // The whole name of an object is its label
            for (var itemIndex = 0; itemIndex < data.items.length; itemIndex++) {
                data.items[itemIndex].labelStart = 0;
            }

            state.objects = data.items;

            if (commandPalette.state === state) {
                commandPalette.render();
            }
        },

        error: function() {
            state.loadFailed = true;

            if (commandPalette.state === state) {
                commandPalette.render();
            }
        }
    });
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.run = function(rowIndex) {

    var entry = commandPalette.state.shown[rowIndex].entry;
    commandPalette.close();

    // A command is a click on its menu link, an object is a visit to its listing
    if (entry.link === undefined) {
        window.location.href = entry.url;
    }
    else {
        entry.link.click();
    }
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.onKeyDown = function(event) {

    // No key pressed in the palette reaches the handlers of the page under it
    event.stopPropagation();

    var state = commandPalette.state;

    if (event.key === 'ArrowDown') {
        event.preventDefault();
        commandPalette.select(state.selected + 1);
    }
    else if (event.key === 'ArrowUp') {
        event.preventDefault();
        commandPalette.select(state.selected - 1);
    }
    else if (event.key === 'Enter') {
        event.preventDefault();

        if (state.shown.length > 0) {
            commandPalette.run(state.selected);
        }
    }
    else if (event.key === 'Tab') {
        event.preventDefault();
    }
    else if (event.key === 'Escape') {
        event.preventDefault();
        window.addEventListener('keyup', commandPalette.stopEscapeRelease, true);
        commandPalette.close();
    }
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.onKeyUp = function(event) {
    event.stopPropagation();
};

// ////////////////////////////////////////////////////////////////////////

// The release of the Escape key which closed the palette does not reach the page
commandPalette.stopEscapeRelease = function(event) {

    if (event.key === 'Escape') {
        event.stopPropagation();
        window.removeEventListener('keyup', commandPalette.stopEscapeRelease, true);
    }
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.onResultsClick = function(event) {

    var row = event.target.closest('.command-palette-row');

    if (row !== null) {
        var rowIndex = parseInt(row.getAttribute('data-index'), 10);
        commandPalette.run(rowIndex);
    }
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.open = function() {

    var config = commandPalette.config;

    var backdrop = document.createElement('div');
    backdrop.className = 'command-palette-backdrop';

    var panel = document.createElement('div');
    panel.className = 'zato-dropdown-menu command-palette';

    var input = document.createElement('input');
    input.className = 'command-palette-input';
    input.type = 'text';
    input.value = config.commandPrefix;
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('spellcheck', 'false');

    var results = document.createElement('div');
    results.className = 'command-palette-results';

    panel.appendChild(input);
    panel.appendChild(results);
    backdrop.appendChild(panel);

    commandPalette.state = {
        backdrop: backdrop,
        input: input,
        results: results,
        previousFocus: document.activeElement,
        objects: null,
        loadFailed: false,
        shown: [],
        selected: 0
    };

    input.addEventListener('input', commandPalette.render);
    backdrop.addEventListener('keydown', commandPalette.onKeyDown);
    backdrop.addEventListener('keyup', commandPalette.onKeyUp);
    results.addEventListener('click', commandPalette.onResultsClick);

    // The input keeps the focus while rows are clicked, a press outside of the panel closes it
    backdrop.addEventListener('mousedown', function(event) {
        if (event.target === backdrop) {
            event.preventDefault();
            commandPalette.close();
        }
        else if (event.target !== input) {
            event.preventDefault();
        }
    });

    document.body.appendChild(backdrop);
    input.focus();

    commandPalette.render();
    commandPalette.loadObjects();
};

// ////////////////////////////////////////////////////////////////////////

commandPalette.close = function() {

    var state = commandPalette.state;
    commandPalette.state = null;

    state.backdrop.remove();
    state.previousFocus.focus();
};

// ////////////////////////////////////////////////////////////////////////

// Capturing, so that the shortcut works also in code editors which bind it themselves
window.addEventListener('keydown', function(event) {

    if (event.key !== commandPalette.config.shortcutKey) {
        return;
    }

    if (event.ctrlKey) {
        event.preventDefault();
        event.stopPropagation();

        if (commandPalette.state === null) {
            commandPalette.open();
        }
    }

}, true);

// ////////////////////////////////////////////////////////////////////////

})(jQuery);
