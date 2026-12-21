// MCP gateway wizard - the workflow tools of a gateway.
//
// Each workflow tool is a deployed workflow that the gateway lists as one tool,
// with the name and the description of the tool, its data access and the settings
// that its instances are started with. The tools travel to the create and edit
// endpoints as one JSON list in a hidden input.

(function($) {

// ////////////////////////////////////////////////////////////////////////

var wizard = $.fn.zato.gateway.mcp.wizard;

wizard.workflowTools = {};
var workflowTools = wizard.workflowTools;

// ////////////////////////////////////////////////////////////////////////

workflowTools.config = {

    // The data the page renders, the list the tools are in and the link adding one
    dataId: 'mcp-wizard-workflow-tools-data',
    listId: 'mcp-wizard-workflow-tools-list',
    addId: 'mcp-wizard-workflow-tools-add',

    // The hidden input the endpoints read the tools from
    inputName: 'mcp_workflow_tools',
    inputClass: 'mcp-wizard-workflow-tools-input',

    rowClass: 'mcp-wizard-workflow-tool',
    fieldClass: 'mcp-wizard-workflow-tool-field',
    labelClass: 'mcp-wizard-workflow-tool-label',
    removeClass: 'mcp-wizard-workflow-tool-remove',

    // The attribute each control of a tool has the key of its value in
    keyAttribute: 'data-key',

    removeLabel: 'Remove',
    noToolsLabel: 'None',
    reviewLabel: 'Workflow tools',

    keys: {
        workflow: 'workflow',
        name: 'name',
        description: 'description',
        dataAccess: 'data_access',
        responds: 'workflow_responds',
        businessKey: 'workflow_business_key'
    },

    labels: {
        workflow: 'Workflow',
        name: 'Tool name',
        description: 'Description',
        dataAccess: 'Data access',
        responds: 'Responds with',
        businessKey: 'Business key'
    }
};

// The deployed workflows, the values of each setting, the defaults of a new tool and the tools of the gateway
workflowTools.data = null;

// ////////////////////////////////////////////////////////////////////////

workflowTools.init = function() {

    var config = workflowTools.config;
    var dataScript = document.getElementById(config.dataId);

    workflowTools.data = JSON.parse(dataScript.textContent);

    var tools = workflowTools.data.tools;

    for(var toolIdx = 0; toolIdx < tools.length; toolIdx++) {
        workflowTools._addRow(tools[toolIdx]);
    }

    $('#' + config.addId).on('click', function() {
        workflowTools._addRow(workflowTools._newTool());
    });
};

// ////////////////////////////////////////////////////////////////////////

// A tool added on the page has no workflow yet and the default of each setting
workflowTools._newTool = function() {

    var keys = workflowTools.config.keys;
    var defaults = workflowTools.data.defaults;

    var out = {};

    out[keys.workflow] = '';
    out[keys.name] = '';
    out[keys.description] = '';
    out[keys.dataAccess] = defaults[keys.dataAccess];
    out[keys.responds] = defaults[keys.responds];
    out[keys.businessKey] = defaults[keys.businessKey];

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// The choices of the select of a tool's workflow, the first of them being no workflow
workflowTools._workflowChoices = function() {

    var workflowNames = workflowTools.data.workflows;
    var out = [['', '']];

    for(var nameIdx = 0; nameIdx < workflowNames.length; nameIdx++) {
        var name = workflowNames[nameIdx];
        out.push([name, name]);
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

workflowTools._buildSelect = function(key, choices, value) {

    var select = document.createElement('select');
    select.setAttribute(workflowTools.config.keyAttribute, key);

    for(var choiceIdx = 0; choiceIdx < choices.length; choiceIdx++) {

        var choice = choices[choiceIdx];

        var option = document.createElement('option');
        option.value = choice[0];
        option.textContent = choice[1];

        select.appendChild(option);
    }

    select.value = value;

    return select;
};

// ////////////////////////////////////////////////////////////////////////

workflowTools._buildInput = function(key, value) {

    var input = document.createElement('input');
    input.type = 'text';
    input.value = value;
    input.setAttribute(workflowTools.config.keyAttribute, key);

    return input;
};

// ////////////////////////////////////////////////////////////////////////

workflowTools._buildField = function(labelText, control) {

    var config = workflowTools.config;

    var field = document.createElement('label');
    field.className = config.fieldClass;

    var label = document.createElement('span');
    label.className = config.labelClass;
    label.textContent = labelText;

    field.appendChild(label);
    field.appendChild(control);

    return field;
};

// ////////////////////////////////////////////////////////////////////////

workflowTools._addRow = function(tool) {

    var config = workflowTools.config;
    var keys = config.keys;
    var labels = config.labels;
    var data = workflowTools.data;

    var row = document.createElement('div');
    row.className = config.rowClass;

    var workflowSelect = workflowTools._buildSelect(keys.workflow, workflowTools._workflowChoices(), tool[keys.workflow]);
    var nameInput = workflowTools._buildInput(keys.name, tool[keys.name]);
    var dataAccessSelect = workflowTools._buildSelect(keys.dataAccess, data.data_access, tool[keys.dataAccess]);
    var descriptionInput = workflowTools._buildInput(keys.description, tool[keys.description]);
    var respondsSelect = workflowTools._buildSelect(keys.responds, data.responds, tool[keys.responds]);
    var businessKeyInput = workflowTools._buildInput(keys.businessKey, tool[keys.businessKey]);

    // A tool without a name of its own is named after its workflow
    workflowSelect.addEventListener('change', function() {
        if(!nameInput.value) {
            nameInput.value = workflowSelect.value;
        }
    });

    var removeLink = document.createElement('a');
    removeLink.href = 'javascript:void(0)';
    removeLink.className = config.removeClass + ' zato-link-face';
    removeLink.textContent = config.removeLabel;

    removeLink.addEventListener('click', function() {
        row.remove();
    });

    row.appendChild(workflowTools._buildField(labels.workflow, workflowSelect));
    row.appendChild(workflowTools._buildField(labels.name, nameInput));
    row.appendChild(workflowTools._buildField(labels.dataAccess, dataAccessSelect));
    row.appendChild(removeLink);
    row.appendChild(workflowTools._buildField(labels.description, descriptionInput));
    row.appendChild(workflowTools._buildField(labels.responds, respondsSelect));
    row.appendChild(workflowTools._buildField(labels.businessKey, businessKeyInput));

    document.getElementById(config.listId).appendChild(row);
};

// ////////////////////////////////////////////////////////////////////////

// The tools as the page has them, each with the value of every control under its key
workflowTools.read = function() {

    var config = workflowTools.config;
    var out = [];

    $('#' + config.listId + ' .' + config.rowClass).each(function() {

        var tool = {};

        $(this).find('[' + config.keyAttribute + ']').each(function() {
            tool[this.getAttribute(config.keyAttribute)] = this.value;
        });

        out.push(tool);
    });

    return out;
};

// ////////////////////////////////////////////////////////////////////////

workflowTools.write = function(form) {

    var config = workflowTools.config;

    form.find('input.' + config.inputClass).remove();

    var input = document.createElement('input');
    input.type = 'hidden';
    input.name = config.inputName;
    input.className = config.inputClass;
    input.value = JSON.stringify(workflowTools.read());

    form.append(input);
};

// ////////////////////////////////////////////////////////////////////////

// One row of the review per tool, its name and its workflow
workflowTools.reviewRows = function() {

    var config = workflowTools.config;
    var keys = config.keys;
    var tools = workflowTools.read();

    var out = [];

    if(tools.length === 0) {
        out.push([config.reviewLabel, config.noToolsLabel]);
        return out;
    }

    for(var toolIdx = 0; toolIdx < tools.length; toolIdx++) {
        var tool = tools[toolIdx];
        out.push([tool[keys.name], tool[keys.workflow]]);
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

})(jQuery);
