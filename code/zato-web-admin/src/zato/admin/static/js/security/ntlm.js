
// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.data_table.NTLM = new Class({
    toString: function() {
        var s = '<NTLM id:{0} name:{1} username:{2}>';
        return String.format(s, this.id ? this.id : '(none)',
                                this.name ? this.name : '(none)',
                                this.username ? this.username : '(none)');
    }
});

// /////////////////////////////////////////////////////////////////////////////

$(document).ready(function() {
    $.fn.zato.data_table.init_sorting('#data-table');
    $.fn.zato.data_table.password_required = false;
    $.fn.zato.data_table.class_ = $.fn.zato.data_table.NTLM;
    $.fn.zato.data_table.new_row_func = $.fn.zato.security.ntlm.data_table.new_row;
    $.fn.zato.data_table.parse();
    $.fn.zato.data_table.setup_forms(['name', 'username', 'realm']);
    var unique_constraints = [
        {field: 'name', entity_type: 'security', attr_name: 'name'},
        {field: 'username', entity_type: 'security', attr_name: 'username',
            filter_name: 'sec_type', filter_value: 'ntlm'}
    ];
    $.each(unique_constraints, function(index, constraint) {
        $.fn.zato.validate_unique('#id_' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
        $.fn.zato.validate_unique('#id_edit-' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
    });
})

// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.security.ntlm.field_descriptions = {
    'id_name': 'A unique name for this definition. ' +
        'Used to identify it in outgoing connections, logs and the dashboard.',
    'id_username': 'The Windows account to log in as, in the DOMAIN\\username format. ' +
        'Outgoing connections use it to authenticate with Windows and Active Directory-protected APIs.',
    'id_password': 'The password of the Windows account. A random one is assigned at creation, ' +
        'change it before the definition is used.',
};

// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.security.ntlm.create = function() {
    $.fn.zato.data_table._create_edit('create', 'Create an NTLM definition', null);
    $.fn.zato.how_it_works.init({
        badgeId: 'create-how-it-works',
        divId: '#create-div',
        descriptions: $.fn.zato.security.ntlm.field_descriptions
    });
}

$.fn.zato.security.ntlm.edit = function(id) {
    $.fn.zato.data_table._create_edit('edit', 'Edit NTLM definition', id);
    $.fn.zato.how_it_works.init({
        badgeId: 'edit-how-it-works',
        divId: '#edit-div',
        descriptions: $.fn.zato.security.ntlm.field_descriptions
    });
}

$.fn.zato.security.ntlm.data_table.new_row = function(item, data, include_tr) {
    var row = '';

    if(include_tr) {
        row += String.format("<tr id='tr_{0}' class='updated'>", item.id);
    }

    row += "<td class='numbering'>&nbsp;</td>";
    row += "<td class='impexp'><input type='checkbox' /></td>";
    row += String.format('<td>{0}</td>', item.name);
    row += String.format('<td>{0}</td>', item.username);
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.data_table.change_password('{0}')\">Change password</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.security.ntlm.edit('{0}')\">Edit</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.security.ntlm.delete_('{0}');\">Delete</a>", item.id));
    row += String.format("<td class='ignore item_id_{0}'>{0}</td>", item.id);

    if(include_tr) {
        row += '</tr>';
    }

    return row;
}

$.fn.zato.security.ntlm.delete_ = function(id) {
    $.fn.zato.data_table.delete_(id, 'td.item_id_',
        'NTLM definition `{0}` deleted',
        'Are you sure you want to delete NTLM definition `{0}`?');
}
