
// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.data_table.KeysightVision = new Class({
    toString: function() {
        var s = '<KeysightVision id:{0} name:{1} is_active:{2}>';
        return String.format(s, this.id ? this.id : '(none)',
                                this.name ? this.name : '(none)',
                                this.is_active ? this.is_active : '(none)');
    }
});

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$(document).ready(function() {
    $.fn.zato.data_table.init_sorting('#data-table');
    $.fn.zato.data_table.class_ = $.fn.zato.data_table.KeysightVision;
    $.fn.zato.data_table.new_row_func = $.fn.zato.vendors.keysight.vision.data_table.new_row;
    $.fn.zato.data_table.parse();
    $.fn.zato.data_table.setup_forms([
        'name',
        'host',
        'username',
        'password',
        'validate_tls',
    ]);

    // These connections are REST wrappers underneath, stored under a prefixed name,
    // so the check runs against the outgoing REST table with the name as stored.
    var unique_constraints = [
        {field: 'name', entity_type: 'outgoing_rest', attr_name: 'name',
            value_prefix: 'KeysightVision.'}
    ];
    $.each(unique_constraints, function(index, constraint) {
        $.fn.zato.validate_unique('#id_' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
        $.fn.zato.validate_unique('#id_edit-' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
    });
})

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.vendors.keysight.vision.field_descriptions = {

    'id_name': 'A unique name for this connection. Used to identify it in logs and the dashboard.',
    'id_is_active': 'Whether this connection can be used. Services cannot look up an inactive connection ' +
        'and pings against it are rejected.',
    'id_host': 'Address of the Vision node\'s management interface, including the scheme, ' +
        'e.g. https://vision.example.com.',
    'id_username': 'Username the connection authenticates with against the Vision node\'s web API.',
    'id_password': 'Password for the username above. ' +
        'After the connection is created, change it with the Change password link.',
};

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.vendors.keysight.vision.create = function() {
    $.fn.zato.data_table._create_edit('create', 'Create a new Keysight Vision Series connection', null);
    $.fn.zato.how_it_works.init({
        badgeId: 'create-how-it-works',
        divId: '#create-div',
        descriptions: $.fn.zato.vendors.keysight.vision.field_descriptions
    });
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.vendors.keysight.vision.edit = function(id) {
    $.fn.zato.data_table._create_edit('edit', 'Update the Keysight Vision Series connection', id);
    $.fn.zato.how_it_works.init({
        badgeId: 'edit-how-it-works',
        divId: '#edit-div',
        descriptions: $.fn.zato.vendors.keysight.vision.field_descriptions
    });
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.vendors.keysight.vision.data_table.new_row = function(item, data, include_tr) {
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
    row += String.format('<td>{0}</td>', item.host);

    // 2
    row += String.format("<td>{0}</td>", item.username);
    row += String.format("<td class='ignore'>{0}</td>", item.validate_tls);

    // 3
    row += String.format('<td>{0}</td>',
        String.format("<a href=\"javascript:$.fn.zato.data_table.change_password('{0}', 'Change password')\">Change password</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.vendors.keysight.vision.edit('{0}')\">Edit</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.vendors.keysight.vision.delete_('{0}');\">Delete</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:void(0)\" onclick=\"$.fn.zato.data_table.ping('{0}', this)\">Ping</a>", item.id));

    // 4
    row += String.format("<td class='ignore item_id_{0}'>{0}</td>", item.id);
    row += String.format("<td class='ignore'>{0}</td>", item.is_active);

    if(include_tr) {
        row += '</tr>';
    }

    return row;
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

$.fn.zato.vendors.keysight.vision.delete_ = function(id) {
    $.fn.zato.data_table.delete_(id, 'td.item_id_',
        'Keysight Vision Series connection `{0}` deleted',
        'Are you sure you want to delete Keysight Vision Series connection `{0}`?');
}

// ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
