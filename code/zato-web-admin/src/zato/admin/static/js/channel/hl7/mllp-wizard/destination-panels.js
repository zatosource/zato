// HL7 MLLP channel wizard - the three panels step 2 opens from its lines.
//
// The destinations panel is the shared badge picker, the same two-zone
// control the security groups and the MCP gateways use - available on the
// left, the ones messages go to on the right, moved by a click or dragged
// across with the marquee and the ghost the picker draws. A destination
// badge has the switch pausing it and the options its kind has.
//
// The service and the reply panels are lists of one pick each, filtered by
// typing, and both read their choices from the rendered Django form, which
// is the one list of options the page has.

(function($) {

// ////////////////////////////////////////////////////////////////////////

var wizard = $.fn.zato.channel.hl7.mllp.wizard;
var destinations = wizard.destinations;

destinations.panels = {};
var panels = destinations.panels;

// ////////////////////////////////////////////////////////////////////////

panels.config = {

    // The key the badge picker keys its elements and its events by
    pickerAction: 'mllp-wizard-destinations',

    titles: {
        destinations: 'Destinations',
        service: 'Handler',
        reply: 'Reply'
    },

    widths: {

        // Two zones side by side, and a row of the right one has a name,
        // a kind and the options of that kind - this is what fits all three
        // without the name having to give way on the first connection
        destinations: 980,
        service: 480,
        reply: 470
    },

    // How narrow the corners may drag a panel - for the destinations that
    // is the width where a row still contains its options and its switch whole
    minWidths: {
        destinations: 700,
        service: 340,
        reply: 380
    },

    labels: {
        available: 'Available',
        assigned: 'Messages go to',
        anyType: '----------',
        filterDestinations: 'Filter destinations',
        filterServices: 'Filter services',
        filterLabel: 'Filter',
        clear: 'Clear',
        services: 'Services',
        workflows: 'Workflows',
        removeService: 'Remove',
        replyFrom: 'The reply comes from',
        nothingToReply: 'Pick a service or a destination first',
        active: 'Active'
    }
};

// ////////////////////////////////////////////////////////////////////////

panels.destinationsPanel = function() {

    var panelsConfig = panels.config;

    var out = {
        title: panelsConfig.titles.destinations,
        width: panelsConfig.widths.destinations,
        minWidth: panelsConfig.minWidths.destinations,
        build: panels._buildDestinations
    };

    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._buildDestinations = function(body) {

    var panelsConfig = panels.config;
    var action = panelsConfig.pickerAction;

    body.appendChild(panels._buildPickerFilter(action));
    body.appendChild(panels._buildPickerZones(action));

    var itemList = panels._buildItemList();

    $.fn.zato.badge_picker.init(action, itemList, {
        make_badge: panels._makeBadge,
        sort_items: panels._sortItems,
        is_assigned: panels._isAssigned,
        filter_badge: panels._filterBadge
    });

    // What the zones hold when the panel closes is what the channel does
    var out = panels._readPicker;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

// The filter row above the zones - the kind of connection, free text and
// the clear button, all three the badge picker's own element ids.
panels._buildPickerFilter = function(action) {

    var labels = panels.config.labels;

    var filter = document.createElement('div');
    filter.className = 'badge-picker-filter';
    filter.id = 'badge-filter-' + action;

    var typeSelect = document.createElement('select');
    typeSelect.className = 'dashboard-select-plain';
    typeSelect.id = 'badge-security-type-' + action;

    var anyOption = document.createElement('option');
    anyOption.value = '';
    anyOption.textContent = labels.anyType;
    typeSelect.appendChild(anyOption);

    var typeList = $.fn.zato.destinations.config.typeList;

    for(var typeIdx = 0; typeIdx < typeList.length; typeIdx++) {

        var typeOption = document.createElement('option');
        typeOption.value = typeList[typeIdx].id;
        typeOption.textContent = typeList[typeIdx].label;
        typeSelect.appendChild(typeOption);
    }

    filter.appendChild(typeSelect);

    var text = document.createElement('input');
    text.type = 'text';
    text.className = 'decision-pick-panel-filter';
    text.id = 'badge-filter-text-' + action;
    text.autocomplete = 'off';
    text.placeholder = labels.filterDestinations;
    filter.appendChild(text);

    var clear = document.createElement('button');
    clear.type = 'button';
    clear.className = 'badge-filter-clear';
    clear.id = 'badge-filter-clear-' + action;
    clear.textContent = labels.clear;
    filter.appendChild(clear);

    var out = filter;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._buildPickerZones = function(action) {

    var labels = panels.config.labels;

    var picker = document.createElement('div');
    picker.className = 'badge-picker';
    picker.id = 'badge-picker-' + action;

    picker.appendChild(panels._buildZone('available-' + action, 'badge-zone-available', labels.available));

    var resizer = document.createElement('div');
    resizer.className = 'badge-picker-resizer';
    picker.appendChild(resizer);

    picker.appendChild(panels._buildZone('assigned-' + action, 'badge-zone-assigned', labels.assigned));

    var out = picker;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._buildZone = function(idSuffix, sideClass, headerText) {

    var zone = document.createElement('div');
    zone.className = 'badge-zone ' + sideClass;
    zone.id = 'badge-zone-' + idSuffix;

    var header = document.createElement('div');
    header.className = 'badge-zone-header';
    header.textContent = headerText + ' (';

    var count = document.createElement('span');
    count.className = 'badge-zone-count';
    count.textContent = '0';
    header.appendChild(count);
    header.appendChild(document.createTextNode(')'));

    zone.appendChild(header);

    var zoneBody = document.createElement('div');
    zoneBody.className = 'badge-zone-body';
    zone.appendChild(zoneBody);

    var out = zone;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Every connection there is, each one knowing whether messages already go
// to it and, if so, in which position, with what options and paused or not.
panels._buildItemList = function() {

    var out = [];

    if(!destinations._connectionData) {
        return out;
    }

    var typeList = $.fn.zato.destinations.config.typeList;

    for(var typeIdx = 0; typeIdx < typeList.length; typeIdx++) {

        var type = typeList[typeIdx];
        var connectionList = destinations._connectionData[type.id];

        for(var connectionIdx = 0; connectionIdx < connectionList.length; connectionIdx++) {
            out.push(panels._buildItem(type, connectionList[connectionIdx].name));
        }
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._buildItem = function(type, connectionName) {

    var out = {
        id: type.id + ':' + connectionName,
        name: connectionName,
        type: type.id,
        typeLabel: type.label,
        is_member: false,
        isActive: true,
        options: {},
        order: -1
    };

    var destinationList = wizard.state.destinationList;

    for(var destinationIdx = 0; destinationIdx < destinationList.length; destinationIdx++) {

        var destination = destinationList[destinationIdx];

        if(destination.type === type.id) {
            if(destination.connection === connectionName) {
                out.is_member = true;
                out.isActive = destination.isActive;
                out.options = destination.options;
                out.order = destinationIdx;
            }
        }
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._isAssigned = function(item) {
    return item.is_member;
};

// ////////////////////////////////////////////////////////////////////////

// The ones already picked keep the order they were picked in, the rest read
// kind by kind - the picked order is the order of one-after-another delivery.
panels._sortItems = function(left, right) {

    if(left.order !== right.order) {
        return left.order - right.order;
    }

    if(left.typeLabel !== right.typeLabel) {
        return left.typeLabel.localeCompare(right.typeLabel);
    }

    var out = left.name.localeCompare(right.name);
    return out;
};

// ////////////////////////////////////////////////////////////////////////

// A badge is one connection, with the switch and the options of its kind
// riding along - the assigned zone is where they are shown.
panels._makeBadge = function(item, num) {

    var badge = document.createElement('div');
    badge.className = 'security-badge wizard-destination-badge';
    badge.setAttribute('data-id', item.id);
    badge.setAttribute('data-name', item.name.toLowerCase());
    badge.setAttribute('data-type', item.type);
    badge.setAttribute('data-connection', item.name);

    var indicator = document.createElement('span');
    indicator.className = 'security-badge-indicator';
    badge.appendChild(indicator);

    var number = document.createElement('span');
    number.className = 'security-badge-number';
    number.textContent = num + '.';
    badge.appendChild(number);

    // The kind comes first and always takes the same width, so every name
    // down the zone starts at the same place
    var kind = document.createElement('span');
    kind.className = 'wizard-destination-kind';
    kind.textContent = item.typeLabel;
    badge.appendChild(kind);

    var name = document.createElement('span');
    name.className = 'security-badge-name';
    name.textContent = item.name;
    badge.appendChild(name);

    badge.appendChild(panels._buildBadgeControls(item));

    var out = $(badge);
    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._buildBadgeControls = function(item) {

    var controls = document.createElement('span');
    controls.className = 'wizard-destination-controls';

    var optionDefList = $.fn.zato.destinations.config.optionList[item.type];

    for(var optionIdx = 0; optionIdx < optionDefList.length; optionIdx++) {
        controls.appendChild(panels._buildOptionInput(item, optionDefList[optionIdx]));
    }

    var active = document.createElement('input');
    active.type = 'checkbox';
    active.className = 'wizard-destination-active';
    active.title = panels.config.labels.active;
    active.checked = item.isActive;
    controls.appendChild(active);

    var out = controls;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

// One option of the destination's kind, e.g. the method a REST call is made
// with - the value travels on the input itself until the panel closes.
panels._buildOptionInput = function(item, optionDef) {

    if(optionDef.kind === 'select') {

        var input = document.createElement('select');

        for(var valueIdx = 0; valueIdx < optionDef.values.length; valueIdx++) {

            var option = document.createElement('option');
            option.value = optionDef.values[valueIdx];
            option.textContent = optionDef.values[valueIdx];
            input.appendChild(option);
        }
    }
    else {
        input = document.createElement('input');
        input.type = 'text';
        input.placeholder = optionDef.placeholder;
    }

    input.className = 'wizard-destination-option';
    input.title = optionDef.label;
    input.setAttribute('data-option', optionDef.id);

    if(item.options[optionDef.id]) {
        input.value = item.options[optionDef.id];
    }

    var out = input;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._filterBadge = function(badge, textWords, typeValue) {

    if(typeValue) {
        if(badge.attr('data-type') !== typeValue) {
            return false;
        }
    }

    var name = badge.attr('data-name');

    for(var wordIdx = 0; wordIdx < textWords.length; wordIdx++) {
        if(name.indexOf(textWords[wordIdx]) === -1) {
            return false;
        }
    }

    return true;
};

// ////////////////////////////////////////////////////////////////////////

// The assigned zone read back into the state, in its own order. A destination is
// addressed by its connection's name alone, so of two connections of one name picked
// under different kinds, the one picked first is the one that stays.
panels._readPicker = function() {

    var assigned = $('#badge-zone-assigned-' + panels.config.pickerAction + ' .badge-zone-body .security-badge');
    var destinationList = [];
    var pickedNames = {};

    assigned.each(function() {

        var badge = $(this);
        var connection = badge.attr('data-connection');

        if(pickedNames[connection]) {
            return;
        }

        pickedNames[connection] = true;

        var options = {};

        badge.find('[data-option]').each(function() {
            if(this.value) {
                options[this.getAttribute('data-option')] = this.value;
            }
        });

        destinationList.push({
            type: badge.attr('data-type'),
            connection: connection,
            isActive: badge.find('.wizard-destination-active').prop('checked'),
            options: options
        });
    });

    wizard.state.destinationList = destinationList;

    destinations.settle();
    destinations.render();
};

// ////////////////////////////////////////////////////////////////////////

panels.servicePanel = function() {

    var panelsConfig = panels.config;

    var out = {
        title: panelsConfig.titles.service,
        width: panelsConfig.widths.service,
        minWidth: panelsConfig.minWidths.service,
        build: panels._buildService
    };

    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._buildService = function(body) {

    var lines = $.fn.zato.decision_lines;
    var labels = panels.config.labels;

    var serviceNameList = panels._handlerNames('service');
    var workflowNameList = panels._handlerNames('workflow');

    var serviceList = document.createElement('div');
    serviceList.className = 'decision-pick-panel-list';

    var workflowList = document.createElement('div');
    workflowList.className = 'decision-pick-panel-list';

    var fill = function(filterText) {

        var pickedService = panels._fillServiceList(serviceList, 'service', 'workflow', serviceNameList, filterText);
        var pickedWorkflow = panels._fillServiceList(workflowList, 'workflow', 'service', workflowNameList, filterText);

        if(pickedService) {
            return pickedService;
        }

        return pickedWorkflow;
    };

    var filter = lines.buildFilter(labels.filterLabel, labels.filterServices, fill);
    body.appendChild(filter.field);

    var serviceLabel = document.createElement('span');
    serviceLabel.className = 'micro-form-label';
    serviceLabel.textContent = labels.services;
    body.appendChild(serviceLabel);

    var picked = fill('');
    body.appendChild(serviceList);

    var workflowLabel = document.createElement('span');
    workflowLabel.className = 'micro-form-label';
    workflowLabel.textContent = labels.workflows;
    body.appendChild(workflowLabel);

    body.appendChild(workflowList);

    // The list opens on the handler the channel already has, halfway down
    // the view, so the ones around it are read as its neighbours. The panel
    // takes its place and its remembered size right after this build, hence
    // the wait for the frame that has the list at its final height.
    if(picked) {
        window.requestAnimationFrame(function() {
            var list = picked.parentNode;
            list.scrollTop = picked.offsetTop - (list.clientHeight - picked.offsetHeight) / 2;
        });
    }

    var out = null;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

// The names of the services or the workflows a channel can hand its messages to
panels._handlerNames = function(fieldName) {

    var out = [];

    wizard.field(fieldName).find('option').each(function() {
        if(this.value) {
            out.push(this.value);
        }
    });

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Returns the row of the service or the workflow the channel runs, when the filter
// leaves it in the list, so the caller can bring it into view.
panels._fillServiceList = function(list, fieldName, otherFieldName, nameList, filterText) {

    var lines = $.fn.zato.decision_lines;
    var current = wizard.field(fieldName).val();
    var picked = null;

    list.textContent = '';

    for(var nameIdx = 0; nameIdx < nameList.length; nameIdx++) {

        var name = nameList[nameIdx];

        if(name.toLowerCase().indexOf(filterText) === -1) {
            continue;
        }

        var row = lines.buildPickRow(name, name === current, panels._pickService(fieldName, otherFieldName, name));
        list.appendChild(row);

        if(name === current) {

            // Clicking the service the channel runs is what leaves it without one, which
            // the name says right after itself rather than through a control of its own
            var remove = document.createElement('span');
            remove.className = 'decision-pick-remove';
            remove.textContent = panels.config.labels.removeService;

            row.querySelector('.decision-pick-name').appendChild(remove);

            picked = row;
        }
    }

    return picked;
};

// ////////////////////////////////////////////////////////////////////////

// The row of one service or workflow knows the name it stands for. Picking the one
// already picked is how the channel is left without a handler at all, and a channel
// has a service or a workflow, never both.
panels._pickService = function(fieldName, otherFieldName, name) {

    var out = function() {

        var field = wizard.field(fieldName);

        if(field.val() === name) {
            field.val('');
        }
        else {
            field.val(name);
            wizard.field(otherFieldName).val('');
        }

        $.fn.zato.decision_lines.closePanel();
        destinations.render();
    };

    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels.replyPanel = function() {

    var panelsConfig = panels.config;

    var out = {
        title: panelsConfig.titles.reply,
        width: panelsConfig.widths.reply,
        minWidth: panelsConfig.minWidths.reply,
        build: panels._buildReply
    };

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// One list of everything that could reply - the service first, then every
// destination messages go to, in the order they were picked in.
panels._buildReply = function(body) {

    var lines = $.fn.zato.decision_lines;
    var labels = panels.config.labels;
    var destinationsConfig = destinations.config;

    var label = document.createElement('span');
    label.className = 'micro-form-label';
    label.textContent = labels.replyFrom;
    body.appendChild(label);

    var list = document.createElement('div');
    list.className = 'decision-pick-panel-list';

    var serviceName = wizard.field('service').val();

    if(serviceName) {

        var isService = wizard.state.respondFrom === destinationsConfig.respondFromService;
        var serviceLabel = destinationsConfig.serviceKindLabel + ' - ' + serviceName;

        list.appendChild(lines.buildPickRow(serviceLabel, isService,
            panels._pickReply(destinationsConfig.respondFromService)));
    }

    var destinationList = wizard.state.destinationList;
    var typeLabelMap = destinations._getTypeLabelMap();

    for(var destinationIdx = 0; destinationIdx < destinationList.length; destinationIdx++) {

        var destination = destinationList[destinationIdx];
        var connection = destination.connection;
        var isPicked = wizard.state.respondFrom === connection;
        var rowLabel = typeLabelMap[destination.type] + ' - ' + connection;

        list.appendChild(lines.buildPickRow(rowLabel, isPicked, panels._pickReply(connection)));
    }

    if(!list.childNodes.length) {

        var empty = document.createElement('div');
        empty.className = 'decision-pick-panel-empty';
        empty.textContent = labels.nothingToReply;
        list.appendChild(empty);
    }

    body.appendChild(list);

    var out = null;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

panels._pickReply = function(name) {

    var out = function() {

        wizard.state.respondFrom = name;

        $.fn.zato.decision_lines.closePanel();
        destinations.render();
    };

    return out;
};

// ////////////////////////////////////////////////////////////////////////

})(jQuery);
