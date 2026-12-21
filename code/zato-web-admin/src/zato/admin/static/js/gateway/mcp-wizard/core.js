// MCP gateway wizard - the wizard kit instance.
//
// The page is rendered by zato/gateway/mcp-wizard.html. The generic
// machinery - the step strip, the name badge, the footer and the save -
// comes from the wizard kit, configured here. This file contains only what
// is MCP's own: the required fields, the help texts, the wizard-wide
// overview and the hidden inputs written on save. The micro-forms
// live in forms.js, the hook services in hooks.js, the PII and data masking
// section in pii.js, data masking in data-masking.js, masking-sets.js,
// masking-popover.js and masking-search.js, and the summaries plus the
// review step in review.js.

(function($) {

// ////////////////////////////////////////////////////////////////////////

var wizard = $.fn.zato.gateway.mcp.wizard;

// The Alerts line of step 2 and its popover - the kit's, named under the page's prefix
wizard.alerts = $.fn.zato.wizard_alerts.create({wizard: wizard, idPrefix: 'mcp-wizard'});

// ////////////////////////////////////////////////////////////////////////

wizard.config_own = {

    // What the button ending either of the two actions says
    saveLabel: 'Save',

    // The sections the review is read in, each group of answers under its own -
    // the missing targets below name them too, which is why they are here rather
    // than in the review module, loaded after this one
    groups: {
        basics: 'Basics',
        tools: 'Tools',
        workflowTools: 'Workflow tools',
        skills: 'Skills',
        security: 'Security',
        shaping: 'Response shaping',
        alerts: 'Alerts',
        hooks: 'Hook services',
        gatewayOptions: 'Gateway options',
        compaction: 'Compaction',
        pii: 'PII and data masking',
        contentSafety: 'Content safety'
    },

    // The connection type the name has to be unique within - generic
    // connection names are unique per type rather than across all of them
    connectionType: 'gateway-mcp',

    // The action the badge pickers on step 1 are registered under - it is
    // what their element ids are derived from, with the security and skills
    // pickers additionally carrying the prefix their loaders add on their own
    pickerAction: 'wizard',
    securityPickerAction: 'sec-wizard',
    skillsPickerAction: 'skills-wizard',

    // What the edit endpoint reads its input under - the edit page's Django
    // form is built with the same prefix and the kit's fieldPrefix follows it
    editFieldPrefix: 'edit-',

    // The names of the hidden inputs the data masking answers and the hook
    // services travel under, which both endpoints read
    maskingInputs: {
        sets: 'mcp_masking_set',
        excluded: 'mcp_masking_excluded',
        customFields: 'mcp_masking_custom_field',
        isCustomEnabled: 'mcp_masking_custom_enabled',
        requestHook: 'mcp_request_hook_service',
        responseHook: 'mcp_response_hook_service'
    }
};

// ////////////////////////////////////////////////////////////////////////

// The instance's own state - the kit adds its keys on top
wizard.state = {

    // Which of the two actions the page is serving
    isEdit: false,

    // The gateway being edited - the badge pickers load with it so the
    // assigned zones open on what the gateway already exposes
    itemId: ''
};

// ////////////////////////////////////////////////////////////////////////

$.fn.zato.wizard_kit.core.setup(wizard, {

    idPrefix: 'mcp-wizard',
    formSelector: '#create-form',

    // How many steps the wizard has
    stepCount: 3,

    // What the create page is - the edit page says so in its init options
    // and the key is switched to the edit prefix before the kit's own init runs
    fieldPrefix: '',
    finishLabel: wizard.config_own.saveLabel,

    // The rows the "How does it work?" badge walks through - the card
    // header with the wizard-wide overview, then anything on a step
    // body holding a labeled field
    helpRowSelector: '.dashboard-card-header, .wizard-name-row, .wizard-field-row, ' +
        '.wizard-option-header, .decision-line, .mcp-wizard-field-grid, .mcp-wizard-pii-fields',

    // Fields that must not be empty on submit
    requiredFields: [
        'name',
        'public_name',
        'url_path',
        'characters_per_token'
    ],

    // Where each of them is read on the review and answered on its step - the
    // name and the path stand on rows of their own, the token estimate is
    // edited in the size caps popover, so the line opening it is what a
    // refused save points at
    missingTargets: {
        name:                 {group: wizard.config_own.groups.basics, label: 'Name'},
        public_name:          {group: wizard.config_own.groups.basics, label: 'Public name',
                               anchorSelector: '#mcp-wizard-row-public-name'},
        url_path:             {group: wizard.config_own.groups.basics, label: 'URL path',
                               anchorSelector: '#mcp-wizard-row-url-path'},
        characters_per_token: {group: wizard.config_own.groups.shaping, label: 'Characters per token',
                               anchorSelector: '#mcp-wizard-line-size-caps'}
    },

    // The name check is scoped to MCP gateways because generic
    // connection names are unique per connection type
    nameUnique: {
        source: 'generic_connection',
        field: 'name',
        filterName: 'type_',
        filterValue: wizard.config_own.connectionType
    },

// ////////////////////////////////////////////////////////////////////////

    onInit: function() {

        var ownConfig = wizard.config_own;

        // The shared control wiring reads its fields under action-derived ids,
        // and on edit the pickers load with the gateway so their assigned
        // zones open on what it already exposes
        var action = wizard.state.isEdit ? 'edit' : 'create';
        var itemId = wizard.state.isEdit ? wizard.state.itemId : null;

        // The size caps line, the Alerts line, the hook services, the option cards of step 2
        // and the PII and data masking section with its industry sets and its data masking line ..
        wizard.forms.initRows();
        wizard.searchBox.init();
        wizard.alerts.init();
        wizard.hooks.init();
        wizard.contentSafety.init();
        wizard.review.initOptionCards();
        wizard.maskingSets.init();
        wizard.dataMasking.init();
        wizard.pii.init();

        // .. the PII multi-selects and the URL allow list chips - the same wiring both actions share ..
        $.fn.zato.gateway.mcp._init_pii_selects(action);
        $.fn.zato.gateway.mcp._init_host_list(action);

        // .. the tools the gateway exposes - the services and the outgoing
        // connections, each source of the one Tools card holding its own
        // picks - plus the security definitions it authenticates with and
        // the skills it serves as prompts ..
        wizard.toolSources.init();
        wizard.workflowTools.init();
        $.fn.zato.gateway.mcp.security_badge_picker.load(ownConfig.pickerAction, itemId);
        $.fn.zato.gateway.mcp.skills_badge_picker.load(ownConfig.pickerAction, itemId);

        // .. the OAuth scopes as chips, on the second tab of the Security card ..
        $.fn.zato.gateway.mcp._init_scope_list(action);
        wizard._initSecurityTabs();

        // .. a live uniqueness indicator for the URL path - the name
        // has its own check through the kit config above ..
        $.fn.zato.validate_unique(wizard.fieldSelector('url_path'), 'channel', 'url_path');

        // .. the public name follows the name until it is edited on its own ..
        wizard._initPublicNameMirror();

        // .. and the email and LLM connections the Alerts popup picks from stay fresh
        // while the page is open - no reloading to pick up new ones.
        var liveConfigs = $.fn.zato.alerts_tab.live_configs(wizard.config.fieldPrefix);

        $.fn.zato.live_form_updates.register(action, liveConfigs);
        $.fn.zato.live_form_updates.start(action);
    },

// ////////////////////////////////////////////////////////////////////////

    beforeSave: function(form) {

        // The badge picks travel as the repeated hidden inputs the create
        // endpoint reads its services and security definitions from ..
        wizard._writeBadgeInputs(form);

        // .. the workflow tools travel as one JSON list ..
        wizard.workflowTools.write(form);

        // .. and the data masking answers and the hook services travel the same way.
        wizard._writeMaskingInputs(form);
    }
});

// ////////////////////////////////////////////////////////////////////////

// The page hands its resolved urls and which of the two actions it is over
// once the DOM is ready, and the kit's own init does the rest.
wizard._kitInit = wizard.init;

wizard.init = function(options) {

    wizard.state.isEdit = options.is_edit;
    wizard.state.itemId = options.item_id;

    // On edit the Django form has the edit- prefix its endpoint reads its
    // input under, and every field lookup in the wizard follows it
    if(options.is_edit) {
        wizard.config.fieldPrefix = wizard.config_own.editFieldPrefix;
    }

    wizard._kitInit(options);

    // The name and the path a gateway already has are its own, so keeping them
    // is not the same as taking someone else's - this is what the uniqueness
    // checks compare each edit against
    if(options.is_edit) {
        wizard._rememberOwnValue(wizard.config.nameField);
        wizard._rememberOwnValue('url_path');
    }
};

// ////////////////////////////////////////////////////////////////////////

wizard._rememberOwnValue = function(fieldName) {

    var field = wizard.field(fieldName);
    field.data('zato-original-value', field.val());
};

// ////////////////////////////////////////////////////////////////////////

// The public name repeats the name as it is typed - on a create from the start,
// on an edit if the two are equal when the page opens. Once the public name
// is typed into, it stays as it was typed, whatever the name becomes later.
wizard._initPublicNameMirror = function() {

    var nameField = wizard.field(wizard.config.nameField);
    var publicNameField = wizard.field('public_name');

    var isMirroring = true;

    if(wizard.state.isEdit) {
        isMirroring = publicNameField.val() === nameField.val();
    }

    nameField.on('input', function() {
        if(isMirroring) {
            publicNameField.val(nameField.val());
        }
    });

    publicNameField.on('input', function() {
        isMirroring = false;
    });
};

// ////////////////////////////////////////////////////////////////////////

// The tabs of the Security card show one pane at a time - the definitions
// it authenticates with, or OAuth with its scopes.
wizard._initSecurityTabs = function() {

    var tabs = $('#mcp-wizard-security-tabs > .dashboard-tab');
    var panes = $('#mcp-wizard-security-body .mcp-wizard-security-pane');

    tabs.on('click', function() {

        var paneName = this.getAttribute('data-pane');

        tabs.each(function() {
            var isActive = this.getAttribute('data-pane') === paneName;
            this.classList.toggle('dashboard-tab-active', isActive);
            this.setAttribute('aria-selected', isActive ? 'true' : 'false');
        });

        panes.each(function() {
            this.classList.toggle('mcp-wizard-security-pane-active', this.getAttribute('data-pane') === paneName);
        });
    });
};

// ////////////////////////////////////////////////////////////////////////

// The assigned zone of one badge picker - where the picks are read from,
// both on save and on the review step.
wizard.assignedBadges = function(pickerAction) {

    var out = $('#badge-zone-assigned-' + pickerAction + ' .badge-zone-body .security-badge');
    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Every pick becomes one hidden input, in the very shape the create
// endpoint reads - mcp_service_* for the services, mcp_<source>_* for the
// connection sources and mcp_security_* for the security definitions.
wizard._writeBadgeInputs = function(form) {

    var ownConfig = wizard.config_own;

    form.find('input.badge-member-input').remove();

    var toolPicks = wizard.toolSources.allAssigned();

    for(var pickIndex = 0; pickIndex < toolPicks.length; pickIndex++) {

        var pick = toolPicks[pickIndex];
        var inputName;

        if(pick.key === 'services') {
            inputName = 'mcp_service_' + pick.name;
        } else {
            inputName = 'mcp_' + pick.key + '_' + pick.name;
        }

        form.append($('<input/>', {
            type: 'hidden',
            name: inputName,
            value: pick.name,
            'class': 'badge-member-input'
        }));
    }

    wizard.assignedBadges(ownConfig.securityPickerAction).each(function() {
        $.fn.zato.gateway.mcp.security_badge_picker_config.inject_hidden_input(form, $(this));
    });

    wizard.assignedBadges(ownConfig.skillsPickerAction).each(function() {
        $.fn.zato.gateway.mcp.skills_badge_picker_config.inject_hidden_input(form, $(this));
    });
};

// ////////////////////////////////////////////////////////////////////////

// The data masking answers and the hook services become hidden inputs - each
// list one input per item under one name, the switch and each hook one input.
wizard._writeMaskingInputs = function(form) {

    var inputNames = wizard.config_own.maskingInputs;
    var masking = wizard.dataMasking.state;
    var hooks = wizard.hooks.state;

    form.find('input.mcp-wizard-masking-input').remove();

    var append = function(name, value) {
        form.append($('<input/>', {
            type: 'hidden',
            name: name,
            value: value,
            'class': 'mcp-wizard-masking-input'
        }));
    };

    var lists = [
        [inputNames.sets, masking.sets],
        [inputNames.excluded, masking.excluded],
        [inputNames.customFields, masking.customFields]
    ];

    for(var listIdx = 0; listIdx < lists.length; listIdx++) {

        var inputName = lists[listIdx][0];
        var values = lists[listIdx][1];

        for(var valueIdx = 0; valueIdx < values.length; valueIdx++) {
            append(inputName, values[valueIdx]);
        }
    }

    append(inputNames.isCustomEnabled, masking.isCustomEnabled ? 'true' : 'false');
    append(inputNames.requestHook, hooks.request);
    append(inputNames.responseHook, hooks.response);
};

// ////////////////////////////////////////////////////////////////////////

// The help texts behind every "How does it work?" badge on the page - the
// map keyed by field name, re-keyed for the popover inputs, plus entries
// for the controls that are not fields at all.
wizard.helpDescriptions = function() {

    var shared = $.fn.zato.gateway.mcp.field_descriptions;

    // The popover micro-forms name their inputs after the fields they mirror,
    // so the kit says each text again under the id its input takes
    var out = wizard.forms.helpDescriptions(shared);

    // The page title contains the wizard-wide overview
    out['mcp-wizard-title'] = wizard.titleHelp();

    // The badge pickers of step 1 ..
    out['badge-filter-text-wizard'] = 'What this gateway exposes as MCP tools - services and outgoing connections, ' +
        'each source on the list holding its own picks. Every assigned item becomes one tool ' +
        'an agent can discover and invoke. ' +
        'Click a badge to move it between the two zones, or drag a whole selection.';
    out['badge-filter-text-skills-wizard'] = 'The skills this gateway serves as MCP prompts. ' +
        'Each assigned skill becomes one prompt an agent can discover and read. ' +
        'Skills are authored on the AI - Skills screen. With none assigned, ' +
        'the gateway serves tools only.';
    out['badge-filter-text-sec-wizard'] = 'Security definitions used to authenticate incoming MCP requests. ' +
        'More than one can be assigned. With none assigned, the gateway refuses every caller.';

    // .. the size caps line of step 2 ..
    out['mcp-wizard-edit-size-caps'] = 'How large a tool response may grow and what happens to one over the cap. ' +
        'The line says what is currently set.';

    // .. the Alerts line and the inputs of its popover ..
    out['mcp-wizard-edit-alerts'] = 'Whether the gateway raises alerts and which ones - tool calls failing in a row, ' +
        'the share of them in the recent traffic, invalid tool calls, rejected responses, rejected and throttled callers, ' +
        'one session calling one tool over and over, slow tool calls, truncated responses, the volume of responses, ' +
        'a gateway that receives no tool calls at all and one that exposes too many tools. ' +
        'All but the last read the gateway\'s audit log, so the audit log option under More options has to be on ' +
        'for anything to be measured.';

    $.extend(out, wizard.alerts.descriptions());

    // .. the two hooks and the line they open from ..
    out[wizard.hooks.config.editLinkId] = 'The services the gateway invokes for every MCP request it receives ' +
        'and for every MCP response it is about to return.';
    out['mcp-wizard-slot-request-hook-chip'] = 'The service invoked each time the gateway receives an MCP request, ' +
        'before the request is processed. It is independent of the services exposed as tools.';
    out['mcp-wizard-slot-response-hook-chip'] = 'The service invoked each time the gateway is about to return ' +
        'an MCP response. It is independent of the services exposed as tools.';

    out[wizard.contentSafety.config.editLinkId] = 'The checks applied to every tool response - secrets, hidden ' +
        'control characters, active HTML and Markdown, and URLs outside the allowed hosts - and what happens ' +
        'to each finding.';

    // .. the options folded away under the More options line ..
    out['mcp-wizard-edit-options'] = 'Input validation and the audit log, and the compaction of responses. ' +
        'The line says what is currently set.';

    // .. the fields masked in every response ..
    out[wizard.dataMasking.config.editLinkId] = 'Fields masked in every tool response, whatever the PII detectors find.';

    // .. and the removal of PII from responses.
    out[wizard.pii.config.editLinkId] = 'Whether the PII detectors remove personal data from tool responses, and which lands and detectors they use.';
    out[wizard.forms.inputId(wizard.maskingPopover.config.customInputField)] = 'Field names masked in addition to the ones selected, one per line.';

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// The wizard-wide overview shown when the page title is clicked - one of
// the regular "How does it work?" stops. Everyone gets the short pitch,
// and the MCP primer waits folded inside for those who want the
// background - the help tooltips are interactive, so the fold can be
// clicked open in place.
wizard.titleHelp = function() {

    var out =
        '<div class="wizard-title-help">' +

        '<p>This wizard creates a gateway - the endpoint through which ' +
        'AI agents reach the services of the platform.</p>' +

        '<p>On <span class="wizard-title-help-step">01</span> you choose how agents connect - ' +
        'the address they call, the services they may invoke and the credentials they ' +
        'authenticate with. ' +
        'On <span class="wizard-title-help-step">02</span> you shape what they receive back - ' +
        'response size, compaction and safety. ' +
        '<span class="wizard-title-help-step">03</span> is a review before the gateway is created.</p>' +

        '<details class="wizard-title-help-details">' +
        '<summary>New to MCP? A 30-second primer</summary>' +
        '<div class="wizard-title-help-primer">' +

        '<p>MCP, the Model Context Protocol, is how AI agents and assistants ' +
        'discover and call tools offered by other systems.</p>' +

        '<p>A gateway is such an offer - it exposes a set of services under one ' +
        'URL path, each service appearing to the agent as one tool with its own ' +
        'input schema.</p>' +

        '<p>Everything an agent receives back flows through the gateway, which is ' +
        'where responses can be capped in size, compacted, cleared of PII and ' +
        'checked for unsafe content. Name the gateway, assign a ' +
        'service and keep the defaults.</p>' +

        '</div>' +
        '</details>' +
        '</div>';

    return out;
};

// ////////////////////////////////////////////////////////////////////////

})(jQuery);
