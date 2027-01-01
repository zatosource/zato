
// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.data_table.SalesforceOutconn = new Class({
    toString: function() {
        var s = '<SalesforceOutconn id:{0} name:{1} is_active:{2}>';
        return String.format(s, this.id ? this.id : '(none)',
                                this.name ? this.name : '(none)',
                                this.is_active ? this.is_active : '(none)');
    }
});

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$(document).ready(function() {
    $.fn.zato.data_table.init_sorting('#data-table');
    $.fn.zato.data_table.class_ = $.fn.zato.data_table.SalesforceOutconn;
    $.fn.zato.data_table.new_row_func = $.fn.zato.cloud.salesforce.data_table.new_row;
    $.fn.zato.data_table.parse();
    $.fn.zato.data_table.setup_forms([
        'name',
        'api_version',
        'address',
        'username',
        'password',
        'consumer_key',
        'consumer_secret',
    ]);

    // Generic connection names are unique per connection type,
    // so the check is scoped to this page's own type.
    var unique_constraints = [
        {field: 'name', entity_type: 'generic_connection', attr_name: 'name',
            filter_name: 'type_', filter_value: 'cloud-salesforce'}
    ];
    $.each(unique_constraints, function(index, constraint) {
        $.fn.zato.validate_unique('#id_' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
        $.fn.zato.validate_unique('#id_edit-' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
    });
})

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.salesforce.field_descriptions = {
    'id_name': 'A unique name for this Salesforce connection. ' +
        'Used to identify it in services, logs and the dashboard.',
    'id_is_active': 'Whether this connection can be used. Services cannot look up an inactive connection.',
    'id_api_version': 'Version of the Salesforce REST API to invoke, e.g. 54.0. ' +
        'The version determines which objects and fields are available to the connection.',
    'id_address': 'Address of the Salesforce instance, e.g. https://example.my.salesforce.com. ' +
        'All API calls the connection makes go to this host.',
    'id_username': 'Username the connection logs in as. Records are read and written ' +
        'with this user\'s permissions.',
    'id_password': 'Password of the user above. Used together with the consumer key and secret ' +
        'to obtain OAuth2 access tokens from Salesforce.',
    'id_consumer_key': 'Consumer key of the connected app created in Salesforce for Zato. ' +
        'Found under the app\'s Manage Consumer Details in Salesforce setup.',
    'id_consumer_secret': 'Consumer secret of the same connected app. ' +
        'Keep it confidential, it works like a password.',
};

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.salesforce.create = function() {
    $.fn.zato.data_table._create_edit('create', 'Create a new Salesforce connection', null);
    $.fn.zato.how_it_works.init({
        badgeId: 'create-how-it-works',
        divId: '#create-div',
        descriptions: $.fn.zato.cloud.salesforce.field_descriptions
    });
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.salesforce.edit = function(id) {
    $.fn.zato.data_table._create_edit('edit', 'Update the Salesforce connection', id);
    $.fn.zato.how_it_works.init({
        badgeId: 'edit-how-it-works',
        divId: '#edit-div',
        descriptions: $.fn.zato.cloud.salesforce.field_descriptions
    });
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.salesforce.data_table.new_row = function(item, data, include_tr) {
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
    row += String.format('<td>{0}</td>', item.address);

    // 2
    row += String.format("<td>{0}</td>", item.username);

    // 3
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.cloud.salesforce.edit('{0}')\">Edit</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.cloud.salesforce.delete_('{0}');\">Delete</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:void(0)\" onclick=\"$.fn.zato.data_table.ping('{0}', this)\">Ping</a>", item.id));
    row += String.format("<td class='ignore item_id_{0}'>{0}</td>", item.id);

    // 4
    row += String.format("<td class='ignore'>{0}</td>", item.is_active);
    row += String.format("<td class='ignore'>{0}</td>", item.username);

    if(include_tr) {
        row += '</tr>';
    }

    return row;
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.salesforce.delete_ = function(id) {
    $.fn.zato.data_table.delete_(id, 'td.item_id_',
        'Salesforce connection `{0}` deleted',
        'Are you sure you want to delete Salesforce connection `{0}`?');
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
