
// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.data_table.MicrosoftPowerAutomateOutconn = new Class({
    toString: function() {
        var s = '<MicrosoftPowerAutomateOutconn id:{0} name:{1} is_active:{2}>';
        return String.format(s, this.id ? this.id : '(none)',
                                this.name ? this.name : '(none)',
                                this.is_active ? this.is_active : '(none)');
    }
});

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$(document).ready(function() {
    $.fn.zato.data_table.init_sorting('#data-table');
    $.fn.zato.data_table.class_ = $.fn.zato.data_table.MicrosoftPowerAutomateOutconn;
    $.fn.zato.data_table.new_row_func = $.fn.zato.cloud.microsoft_power_automate.data_table.new_row;
    $.fn.zato.data_table.parse();
    $.fn.zato.data_table.setup_forms([
        'name',
        'address',
        'tenant_id',
        'client_id',
        'environment_id',
    ]);

    // Generic connection names are unique per connection type,
    // so the check is scoped to this page's own type.
    var unique_constraints = [
        {field: 'name', entity_type: 'generic_connection', attr_name: 'name',
            filter_name: 'type_', filter_value: 'cloud-microsoft-power-automate'}
    ];
    $.each(unique_constraints, function(index, constraint) {
        $.fn.zato.validate_unique('#id_' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
        $.fn.zato.validate_unique('#id_edit-' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
    });
})

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.microsoft_power_automate.field_descriptions = {
    'id_name': 'A unique name for this Power Automate connection. ' +
        'Used to identify it in services, logs and the dashboard.',
    'id_is_active': 'Whether this connection can be used. Services cannot look up an inactive connection.',
    'id_address': 'Address of the Power Automate API, e.g. https://api.flow.microsoft.com. ' +
        'Change it only when using a non-default cloud.',
    'id_tenant_id': 'Directory (tenant) ID of the Microsoft Entra tenant the connection signs in to. ' +
        'Found on the overview page of the app registration in the Azure portal.',
    'id_client_id': 'Application (client) ID of the Azure app registration the connection authenticates as. ' +
        'The app needs permissions to call the Power Automate API.',
    'id_client_secret': 'Value of a client secret created for the app registration. ' +
        'Secrets expire in Azure and need to be rotated periodically.',
    'id_environment_id': 'ID of the Power Platform environment whose flows the connection works with. ' +
        'Found under Environments in the Power Platform admin center.',
};

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.microsoft_power_automate.create = function() {
    $.fn.zato.data_table._create_edit('create', 'Create a new Microsoft Power Automate connection', null);
    $.fn.zato.how_it_works.init({
        badgeId: 'create-how-it-works',
        divId: '#create-div',
        descriptions: $.fn.zato.cloud.microsoft_power_automate.field_descriptions
    });
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.microsoft_power_automate.edit = function(id) {
    $.fn.zato.data_table._create_edit('edit', 'Update the Microsoft Power Automate connection', id);
    $.fn.zato.how_it_works.init({
        badgeId: 'edit-how-it-works',
        divId: '#edit-div',
        descriptions: $.fn.zato.cloud.microsoft_power_automate.field_descriptions
    });
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.microsoft_power_automate.data_table.new_row = function(item, data, include_tr) {
    let row = '';

    if(include_tr) {
        row += String.format("<tr id='tr_{0}' class='updated'>", item.id);
    }

    let is_active = item.is_active == true;

    row += "<td class='numbering'>&nbsp;</td>";
    row += "<td class='impexp'><input type='checkbox' /></td>";

    // 1
    row += String.format('<td>{0}</td>', item.name);
    row += String.format('<td>{0}</td>', is_active ? 'Yes' : 'No');
    row += String.format('<td>{0}</td>', item.tenant_id);
    row += String.format('<td>{0}</td>', item.client_id);
    row += String.format('<td>{0}</td>', item.environment_id);

    // 2
    row += String.format('<td>{0}</td>',
        String.format("<a href=\"javascript:$.fn.zato.data_table.change_password('{0}', 'Change secret')\">Change secret</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.cloud.microsoft_power_automate.edit('{0}')\">Edit</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.cloud.microsoft_power_automate.delete_('{0}');\">Delete</a>", item.id));

    // 3
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:void(0)\" onclick=\"$.fn.zato.data_table.ping('{0}', this)\">Ping</a>", item.id));
    row += String.format("<td class='ignore'>{0}</td>", item.address);

    // 4
    row += String.format("<td class='ignore item_id_{0}'>{0}</td>", item.id);
    row += String.format("<td class='ignore'>{0}</td>", item.is_active);

    if(include_tr) {
        row += '</tr>';
    }

    return row;
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.microsoft_power_automate.delete_ = function(id) {
    $.fn.zato.data_table.delete_(id, 'td.item_id_',
        'Microsoft Power Automate connection `{0}` deleted',
        'Are you sure you want to delete Microsoft Power Automate connection `{0}`?');
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
