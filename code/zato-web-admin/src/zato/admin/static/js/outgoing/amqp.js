
// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.data_table.OutgoingAMQP = new Class({
    toString: function() {
        var s = '<OutgoingAMQP id:{0} name:{1}>';
        return String.format(s, this.id ? this.id : '(none)',
                                this.name ? this.name : '(none)',
                            );
    }
});

// /////////////////////////////////////////////////////////////////////////////

$(document).ready(function() {
    $.fn.zato.data_table.init_sorting('#data-table');
    $.fn.zato.data_table.class_ = $.fn.zato.data_table.OutgoingAMQP;
    $.fn.zato.data_table.new_row_func = $.fn.zato.outgoing.amqp.data_table.new_row;
    $.fn.zato.data_table.parse();
    $.fn.zato.data_table.setup_forms(['name', 'address', 'username', 'password', 'delivery_mode', 'priority', 'pool_size']);

    // A blank password on the edit form keeps the stored one
    $.fn.zato.data_table.remove_field_required('#id_edit-password');

    var unique_constraints = [
        {field: 'name', entity_type: 'outgoing_amqp', attr_name: 'name'}
    ];
    $.each(unique_constraints, function(i, c) {
        $.fn.zato.validate_unique('#id_' + c.field, c.entity_type, c.attr_name);
        $.fn.zato.validate_unique('#id_edit-' + c.field, c.entity_type, c.attr_name);
    });

    // Open the create form right away when the URL asks for it.
    $.fn.zato.data_table.maybe_open_create_form($.fn.zato.outgoing.amqp.create);
})

// /////////////////////////////////////////////////////////////////////////////

// One implementation serves every subtype of the AMQP connections, e.g. plain AMQP or Azure Service Bus,
// and the page config says which one this page is, hence the descriptions are built at call time.
$.fn.zato.outgoing.amqp.get_field_descriptions = function() {
    var config = $.fn.zato.outgoing.amqp.config;
    return {
        'id_name': 'A unique name for this connection. ' +
            'Services publish messages through it, referring to it by this exact name.',
        'id_address': 'Address of the broker as host:port, e.g. ' + config.address_example + '.',
        'id_username': 'Username the connection authenticates with.',
        'id_password': 'Password matching the username above. Stored encrypted in the Zato database. ' +
            'When updating a connection, a blank field keeps the current password.',
        'id_content_type': 'MIME type stamped on published messages, e.g. application/json or text/xml. ' +
            'Consumers use it to decide how to parse the body.',
        'id_content_encoding': 'Content encoding property of published messages, e.g. utf-8. ' +
            'Tells consumers how the body bytes are encoded.',
        'id_app_id': 'Application ID stamped on published messages. ' +
            'Lets consumers tell which producer a message came from.',
        'id_pool_size': 'How many connections to the broker the pool keeps open. ' +
            'Each service publishing concurrently needs one connection. The default is 10.',
        'id_priority': 'Priority stamped on published messages, 0 to 9, with 9 the most urgent. ' +
            'Brokers deliver higher priorities first on queues that support priorities. The default is 5.',
        'id_delivery_mode': 'Whether messages survive a broker restart. Persistent ones are written to disk, ' +
            'non-persistent ones stay in memory only and are faster to publish.',
    };
}

// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.outgoing.amqp.create = function() {
    var config = $.fn.zato.outgoing.amqp.config;
    $.fn.zato.data_table._create_edit('create', 'Create a new outgoing ' + config.label + ' connection', null);
    $.fn.zato.how_it_works.init({
        badgeId: 'create-how-it-works',
        divId: '#create-div',
        descriptions: $.fn.zato.outgoing.amqp.get_field_descriptions()
    });
}

$.fn.zato.outgoing.amqp.edit = function(id) {
    var config = $.fn.zato.outgoing.amqp.config;
    $.fn.zato.data_table._create_edit('edit', 'Update outgoing ' + config.label + ' connection', id);
    $.fn.zato.how_it_works.init({
        badgeId: 'edit-how-it-works',
        divId: '#edit-div',
        descriptions: $.fn.zato.outgoing.amqp.get_field_descriptions()
    });
}

$.fn.zato.outgoing.amqp.data_table.new_row = function(item, data, include_tr) {
    var row = '';

    if(include_tr) {
        row += String.format("<tr id='tr_{0}' class='updated'>", item.id);
    }

    var is_active = item.is_active == true;

    // Numbering and checkbox
    row += "<td class='numbering'>&nbsp;</td>";
    row += "<td class='impexp'><input type='checkbox' /></td>";

    // Visible columns: name, active, address, username, app ID
    row += String.format('<td>{0}</td>', item.name);
    row += String.format('<td style="text-align:center">{0}</td>', is_active ? 'Yes' : 'No');
    row += String.format('<td style="text-align:center">{0}</td>', item.address || $.fn.zato.empty_value);
    row += String.format('<td style="text-align:center">{0}</td>', item.username || $.fn.zato.empty_value);
    row += String.format('<td style="text-align:center">{0}</td>', item.app_id || $.fn.zato.empty_value);

    // Action buttons
    var config = $.fn.zato.outgoing.amqp.config;
    row += String.format('<td><a href="/zato/outgoing/' + config.path_segment + '/invoke/{0}/{1}/{2}/">Publish</a></td>',
        item.id, item.name, $.fn.zato.slugify(item.name));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.outgoing.amqp.edit('{0}')\">Edit</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.outgoing.amqp.delete_('{0}');\">Delete</a>", item.id));

    if(config.has_ping) {
        row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:void(0)\" onclick=\"$.fn.zato.data_table.ping('{0}', this)\">Ping</a>", item.id));
    }

    // Hidden columns
    row += String.format("<td class='ignore item_id_{0}'>{0}</td>", item.id);
    row += String.format("<td class='ignore'>{0}</td>", is_active);
    row += String.format("<td class='ignore'>{0}</td>", item.delivery_mode || '');
    row += String.format("<td class='ignore'>{0}</td>", item.priority || '');
    row += String.format("<td class='ignore'>{0}</td>", item.content_type || '');
    row += String.format("<td class='ignore'>{0}</td>", item.content_encoding || '');
    row += String.format("<td class='ignore'>{0}</td>", item.expiration || '');
    row += String.format("<td class='ignore'>{0}</td>", item.pool_size || '');
    row += String.format("<td class='ignore'>{0}</td>", item.user_id || '');
    row += String.format("<td class='ignore'>{0}</td>", item.app_id || '---');

    if(include_tr) {
        row += '</tr>';
    }

    return row;
}

$.fn.zato.outgoing.amqp.delete_ = function(id) {
    var config = $.fn.zato.outgoing.amqp.config;
    $.fn.zato.data_table.delete_(id, 'td.item_id_',
        'Outgoing ' + config.label + ' connection `{0}` deleted',
        'Are you sure you want to delete outgoing ' + config.label + ' connection `{0}`?');
}
