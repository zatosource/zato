
// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.data_table.ConfluenceOutconn = new Class({
    toString: function() {
        var s = '<ConfluenceOutconn id:{0} name:{1} is_active:{2}>';
        return String.format(s, this.id ? this.id : '(none)',
                                this.name ? this.name : '(none)',
                                this.is_active ? this.is_active : '(none)');
    }
});

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$(document).ready(function() {
    $.fn.zato.data_table.init_sorting('#data-table');
    $.fn.zato.data_table.class_ = $.fn.zato.data_table.ConfluenceOutconn;
    $.fn.zato.data_table.new_row_func = $.fn.zato.cloud.confluence.data_table.new_row;
    $.fn.zato.data_table.parse();
    $.fn.zato.data_table.setup_forms([
        'name',
        'api_version',
        'address',
        'username',
    ]);

    // Generic connection names are unique per connection type,
    // so the check is scoped to this page's own type.
    var unique_constraints = [
        {field: 'name', entity_type: 'generic_connection', attr_name: 'name',
            filter_name: 'type_', filter_value: 'cloud-confluence'}
    ];
    $.each(unique_constraints, function(index, constraint) {
        $.fn.zato.validate_unique('#id_' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
        $.fn.zato.validate_unique('#id_edit-' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
    });
})

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.confluence.field_descriptions = {
    'id_name': 'A unique name for this Confluence connection. ' +
        'Used to identify it in services, logs and the dashboard.',
    'id_is_active': 'Whether this connection can be used. Services cannot look up an inactive connection.',
    'id_is_cloud': 'Whether this is a Confluence Cloud instance rather than a self-hosted Server ' +
        'or Data Center one. Cloud uses email plus API token authentication.',
    'id_api_version': 'Version of the Confluence REST API to invoke. ' +
        'The default of 3 is correct for Cloud instances, self-hosted ones typically use version 1.',
    'id_address': 'Base address of the Confluence instance, e.g. https://example.atlassian.net. ' +
        'All API calls the connection makes go to this host.',
    'id_username': 'Email address or username the connection authenticates as. ' +
        'Content is read and written with this user\'s permissions. ' +
        'The API token is set separately with the Change API token link.',
};

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.confluence.create = function() {
    $.fn.zato.data_table._create_edit('create', 'Create a new Confluence connection', null);
    $.fn.zato.how_it_works.init({
        badgeId: 'create-how-it-works',
        divId: '#create-div',
        descriptions: $.fn.zato.cloud.confluence.field_descriptions
    });
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.confluence.edit = function(id) {
    $.fn.zato.data_table._create_edit('edit', 'Update the Confluence connection', id);
    $.fn.zato.how_it_works.init({
        badgeId: 'edit-how-it-works',
        divId: '#edit-div',
        descriptions: $.fn.zato.cloud.confluence.field_descriptions
    });
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.confluence.data_table.new_row = function(item, data, include_tr) {
    let row = '';

    if(include_tr) {
        row += String.format("<tr id='tr_{0}' class='updated'>", item.id);
    }

    let is_active = item.is_active == true;
    let is_cloud = item.is_cloud == true;

    row += "<td class='numbering'>&nbsp;</td>";
    row += "<td class='impexp'><input type='checkbox' /></td>";

    // 1
    row += String.format('<td>{0}</td>', item.name);
    row += String.format('<td>{0}</td>', is_active ? 'Yes' : 'No');
    row += String.format('<td>{0}</td>', item.address);

    // 2
    row += String.format("<td>{0}</td>", item.username);
    row += String.format("<td>{0}</td>", item.api_version);
    row += String.format('<td>{0}</td>', is_cloud ? 'Yes' : 'No');

    // 3
    row += String.format('<td>{0}</td>',
        String.format("<a href=\"javascript:$.fn.zato.data_table.change_password('{0}', 'Change API token')\">Change API token</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.cloud.confluence.edit('{0}')\">Edit</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.cloud.confluence.delete_('{0}');\">Delete</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:void(0)\" onclick=\"$.fn.zato.data_table.ping('{0}', this)\">Ping</a>", item.id));

    // 4
    row += String.format("<td class='ignore item_id_{0}'>{0}</td>", item.id);
    row += String.format("<td class='ignore'>{0}</td>", item.is_active);
    row += String.format("<td class='ignore'>{0}</td>", item.username);

    if(include_tr) {
        row += '</tr>';
    }

    return row;
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.cloud.confluence.delete_ = function(id) {
    $.fn.zato.data_table.delete_(id, 'td.item_id_',
        'Confluence connection `{0}` deleted',
        'Are you sure you want to delete Confluence connection `{0}`?');
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
