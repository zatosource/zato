
// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.data_table.LLM = new Class({
    toString: function() {
        var s = '<LLM id:{0} name:{1} is_active:{2}';
        return String.format(s, this.id ? this.id : '(none)',
                                this.name ? this.name : '(none)',
                                this.is_active ? this.is_active : '(none)');
    }
});

// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.outgoing.llm.config = {
    'custom_label': 'Custom',
    'custom_value': 'zato-custom-model',
    'connection_type': 'outconn-llm'
};

// /////////////////////////////////////////////////////////////////////////////

$(document).ready(function() {
    $.fn.zato.alerts_tab.init({config_id: 'out-llm-alerts-tab-config'});
    $.fn.zato.data_table.init_sorting('#data-table');
    $.fn.zato.data_table.password_required = false;
    $.fn.zato.data_table.class_ = $.fn.zato.data_table.LLM;
    $.fn.zato.data_table.new_row_func = $.fn.zato.outgoing.llm.data_table.new_row;
    $.fn.zato.data_table.parse();
    $.fn.zato.data_table.setup_forms(['name', 'address', 'model', 'pool_size', 'timeout', 'max_tokens',
        'max_history_turns', 'chat_expiry']);
    // Generic connection names are unique per connection type, so the check
    // must be scoped to LLM connections - otherwise any other generic
    // connection of the same name would report the name as taken.
    var unique_constraints = [
        {field: 'name', entity_type: 'generic_connection', attr_name: 'name',
            filter_name: 'type_', filter_value: $.fn.zato.outgoing.llm.config.connection_type}
    ];
    $.each(unique_constraints, function(index, constraint) {
        $.fn.zato.validate_unique('#id_' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
        $.fn.zato.validate_unique('#id_edit-' + constraint.field, constraint.entity_type, constraint.attr_name, constraint);
    });

    // Maps each catalog model's wire id to its provider, for address auto-fill
    $.fn.zato.outgoing.llm.model_providers = {};
    $.each($.fn.zato.outgoing.llm.models, function(ignored, model) {
        $.fn.zato.outgoing.llm.model_providers[model.id] = model.provider;
    });

    $.fn.zato.outgoing.llm.init_model_select('create');
    $.fn.zato.outgoing.llm.init_model_select('edit');

    // A hand-edited address decides on its own whether the API key is still required
    $.fn.zato.outgoing.llm.get_address_input('create').on('input', function() {
        $.fn.zato.outgoing.llm.update_secret_required('create');
    });

    // Typing a key makes the field non-empty, so any "required field" attention goes away
    $('#id_secret').on('input', function() {
        if($(this).val()) {
            $.fn.zato.cleanup_elem_css_attention($(this));
        }
    });

    // The Alerts tab's connection picks follow what is created on other pages while the dialog is open
    $.fn.zato.live_form_updates.register('create', $.fn.zato.alerts_tab.live_configs(''));
    $.fn.zato.live_form_updates.register('edit', $.fn.zato.alerts_tab.live_configs('edit-'));

    // Another page, e.g. an Alerts tab, may link here to have a connection created right away
    $.fn.zato.data_table.maybe_open_create_form($.fn.zato.outgoing.llm.create);
})

// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.outgoing.llm.field_descriptions = {
    'id_name': 'A unique name for this connection. Services look it up by this name through self.llm[name].',
    'id_is_active': 'Whether this connection can be used. Services cannot look up an inactive connection.',
    'id_pool_size': 'How many HTTP clients the pool keeps ready. Each concurrent call checks one out.',
    'id_model': 'The model every call through this connection uses. Pick one from the list or choose Custom ' +
        'and enter any name by hand - any OpenAI-compatible API and model works, e.g. Ollama, vLLM or LiteLLM.',
    'id_address': 'The base URL of the API to call. It follows the model you pick and you can point it ' +
        'at any self-hosted or proxy endpoint.',
    'id_secret': 'The API key sent with each call. Required for hosted providers while self-hosted endpoints ' +
        'may not need one. Later on, it can be updated with the Change API key link.',
    'id_timeout': 'How many seconds to wait for the provider\'s response.',
    'id_max_tokens': 'The most tokens the model may generate per reply, sent to providers that require it.',
    'id_max_history_turns': 'How many past turns of a chat are sent to the provider - a turn is one user ' +
        'message plus the assistant\'s reply. Older turns stay in the cache until they expire.',
    'id_chat_expiry': 'How many seconds a chat\'s history is kept in the cache after its last message.',
};

// /////////////////////////////////////////////////////////////////////////////

// Returns the model text input of a form
$.fn.zato.outgoing.llm.get_model_input = function(form_type) {
    var prefix = form_type == 'edit' ? 'edit-' : '';
    return $('#id_' + prefix + 'model');
}

// Returns the address input of a form
$.fn.zato.outgoing.llm.get_address_input = function(form_type) {
    var prefix = form_type == 'edit' ? 'edit-' : '';
    return $('#id_' + prefix + 'address');
}

// /////////////////////////////////////////////////////////////////////////////

// Returns true if the address is one of the provider defaults
$.fn.zato.outgoing.llm.is_default_address = function(value) {
    var out = false;
    $.each($.fn.zato.outgoing.llm.addresses, function(ignored, address) {
        if(value == address) {
            out = true;
        }
    });
    return out;
}

// Replaces a form's address only when the user has not customized it -
// an empty address or one of the provider defaults is fair game,
// anything entered by hand is left alone.
$.fn.zato.outgoing.llm.update_address = function(form_type, new_value) {
    var address_input = $.fn.zato.outgoing.llm.get_address_input(form_type);
    var current = address_input.val();
    if(current == '' || $.fn.zato.outgoing.llm.is_default_address(current)) {
        address_input.val(new_value);

        // A freshly filled-in address is valid again, so any earlier
        // "required field" attention must go away with it.
        if(new_value) {
            $.fn.zato.cleanup_elem_css_attention(address_input);
        }
    }

    // Whether the key is needed follows from where the address points now
    $.fn.zato.outgoing.llm.update_secret_required(form_type);
}

// /////////////////////////////////////////////////////////////////////////////

// Hosted providers always demand a key while self-hosted endpoints may not,
// so the create form's API key is required exactly when the address
// points at one of the provider defaults. The edit form has no key field
// at all - keys are changed there through the Change API key link.
$.fn.zato.outgoing.llm.update_secret_required = function(form_type) {

    if(form_type != 'create') {
        return;
    }

    var secret_input = $('#id_secret');
    var address = $.fn.zato.outgoing.llm.get_address_input(form_type).val();

    // The validator selects fields by the data-zato-validator-required attribute,
    // not by the required class, so it is the attribute that has to be toggled here.
    if($.fn.zato.outgoing.llm.is_default_address(address)) {
        secret_input.addClass('required');
        $.fn.zato.data_table.set_field_required('#id_secret');
    }
    else {
        secret_input.removeClass('required');
        $.fn.zato.data_table.remove_field_required('#id_secret');
        $.fn.zato.cleanup_elem_css_attention(secret_input);
    }
}

// /////////////////////////////////////////////////////////////////////////////

// Fills a form's model select with the catalog models plus Custom and wires it
// to the model text input - the input is what is submitted, the select drives it.
$.fn.zato.outgoing.llm.init_model_select = function(form_type) {

    var select = $('#llm-model-select-' + form_type);
    var input = $.fn.zato.outgoing.llm.get_model_input(form_type);

    // The options show the friendly names but store the wire ids the input receives
    $.each($.fn.zato.outgoing.llm.models, function(ignored, model) {
        select.append($('<option/>').attr('value', model.id).text(model.name));
    });
    select.append($('<option/>')
        .attr('value', $.fn.zato.outgoing.llm.config.custom_value)
        .text($.fn.zato.outgoing.llm.config.custom_label));

    // Picking a catalog model fills in both the input and the provider's address,
    // picking Custom clears the input so a model id can be entered by hand -
    // in both cases the address changes only if the user has not customized it.
    select.on('change', function() {
        var selected = select.val();
        if(selected == $.fn.zato.outgoing.llm.config.custom_value) {
            input.val('');
            input.trigger('focus');
            $.fn.zato.outgoing.llm.update_address(form_type, '');
        }
        else {
            input.val(selected);

            // The input is filled in now, so any earlier "required field" attention must go away
            $.fn.zato.cleanup_elem_css_attention(input);

            var provider = $.fn.zato.outgoing.llm.model_providers[selected];
            $.fn.zato.outgoing.llm.update_address(form_type, $.fn.zato.outgoing.llm.addresses[provider]);
        }
    });

    // Editing the input by hand flips the select to Custom the moment the text
    // no longer matches a catalog model, so the select never misrepresents the input.
    // Only a change of the select's state may touch the address - keystrokes that
    // keep the state as it was must not keep clearing what the user typed in.
    input.on('input', function() {

        // Typing anything makes the input non-empty, so the "required field" attention goes away
        if(input.val()) {
            $.fn.zato.cleanup_elem_css_attention(input);
        }

        var before = select.val();
        $.fn.zato.outgoing.llm.sync_model_select(form_type);
        var after = select.val();

        if(after != before) {
            if(after == $.fn.zato.outgoing.llm.config.custom_value) {
                $.fn.zato.outgoing.llm.update_address(form_type, '');
            }
            else {
                var provider = $.fn.zato.outgoing.llm.model_providers[after];
                $.fn.zato.outgoing.llm.update_address(form_type, $.fn.zato.outgoing.llm.addresses[provider]);
            }
        }
    });
}

// /////////////////////////////////////////////////////////////////////////////

// Points a form's model select at the entry matching the model input's wire id,
// falling back to Custom for anything typed in by hand.
$.fn.zato.outgoing.llm.sync_model_select = function(form_type) {

    var select = $('#llm-model-select-' + form_type);
    var input = $.fn.zato.outgoing.llm.get_model_input(form_type);
    var value = input.val();

    if(value in $.fn.zato.outgoing.llm.model_providers) {
        select.val(value);
    }
    else {
        select.val($.fn.zato.outgoing.llm.config.custom_value);
    }
}

// /////////////////////////////////////////////////////////////////////////////

// A dialog always opens with its More options block collapsed,
// no matter what state the previous open left it in.
$.fn.zato.outgoing.llm.collapse_more_options = function(form_type) {
    $('.llm-more-options-' + form_type).each(function(ignored, elem) {
        $.fn.zato.toggle_visible_hidden(elem, false);
    });
}

// /////////////////////////////////////////////////////////////////////////////

// The two tabs of a create or edit dialog - the connection's own fields and the Alerts tab
$.fn.zato.outgoing.llm.tab_labels = function() {
    var out = {
        config: 'Config',
        alerts: $.fn.zato.alerts_tab.tab_label()
    };
    return out;
}

// Where a create or edit dialog opens - a little above the middle of the window, so the taller
// Alerts tab has room to grow under it, and never past the window's edges
$.fn.zato.outgoing.llm.dialog_position = {
    my: 'center',
    at: 'center center-12%',
    of: window,
    collision: 'fit'
};

$.fn.zato.outgoing.llm._reset_tabs = function(action) {
    $('#' + action + '-div').dialog('option', 'position', $.fn.zato.outgoing.llm.dialog_position);
    $.fn.zato.form_tabs.reset({
        div_id:       '#' + action + '-div',
        panel_prefix: 'out-llm-' + action + '-tab-panel-',
        default_tab:  'config',
        tab_labels:   $.fn.zato.outgoing.llm.tab_labels()
    });
}

// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.outgoing.llm.create = function() {
    $.fn.zato.outgoing.llm._reset_tabs('create');
    $.fn.zato.data_table._create_edit('create', 'Create a new outgoing LLM connection', null);
    $.fn.zato.outgoing.llm.sync_model_select('create');
    $.fn.zato.outgoing.llm.collapse_more_options('create');
    $.fn.zato.outgoing.llm.update_secret_required('create');
    $.fn.zato.alerts_tab.bind({
        panel_id: 'out-llm-create-tab-panel-alerts',
        field_prefix: ''
    });
    $.fn.zato.how_it_works.init({
        badgeId: 'create-how-it-works',
        divId: '#create-div',
        fieldSelector: 'table.form-data tr, .decision-line',
        descriptions: $.extend({}, $.fn.zato.outgoing.llm.field_descriptions, $.fn.zato.alerts_tab.descriptions())
    });
}

$.fn.zato.outgoing.llm.edit = function(id) {
    $.fn.zato.outgoing.llm._reset_tabs('edit');
    $.fn.zato.data_table._create_edit('edit', 'Update the outgoing LLM connection', id);
    $.fn.zato.outgoing.llm.sync_model_select('edit');
    $.fn.zato.outgoing.llm.collapse_more_options('edit');
    $.fn.zato.alerts_tab.bind({
        panel_id: 'out-llm-edit-tab-panel-alerts',
        field_prefix: 'edit-'
    });
    $.fn.zato.how_it_works.init({
        badgeId: 'edit-how-it-works',
        divId: '#edit-div',
        fieldSelector: 'table.form-data tr, .decision-line',
        descriptions: $.extend({}, $.fn.zato.outgoing.llm.field_descriptions, $.fn.zato.alerts_tab.descriptions())
    });
}

// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.outgoing.llm.data_table.new_row = function(item, data, include_tr) {
    var row = '';

    if(include_tr) {
        row += String.format("<tr id='tr_{0}' class='updated'>", item.id);
    }

    var is_active = item.is_active == true;

    row += "<td class='numbering'>&nbsp;</td>";
    row += "<td class='impexp'><input type='checkbox' /></td>";
    row += String.format('<td>{0}</td>', item.name);
    row += String.format('<td>{0}</td>', is_active ? 'Yes' : 'No');
    row += String.format('<td>{0}</td>', item.model);
    row += String.format('<td>{0}</td>', item.address);
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.data_table.change_password('{0}')\">Change API key</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.outgoing.llm.edit('{0}')\">Edit</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:$.fn.zato.outgoing.llm.delete_('{0}');\">Delete</a>", item.id));
    row += String.format('<td>{0}</td>', String.format("<a href=\"javascript:void(0)\" onclick=\"$.fn.zato.data_table.ping('{0}', this)\">Ping</a>", item.id));
    row += String.format("<td class='ignore item_id_{0}'>{0}</td>", item.id);
    row += String.format("<td class='ignore'>{0}</td>", is_active);
    row += String.format("<td class='ignore'>{0}</td>", item.pool_size);
    row += String.format("<td class='ignore'>{0}</td>", item.timeout);
    row += String.format("<td class='ignore'>{0}</td>", item.max_tokens);
    row += String.format("<td class='ignore'>{0}</td>", item.max_history_turns);
    row += String.format("<td class='ignore'>{0}</td>", item.chat_expiry);

    // The Alerts tab
    row += $.fn.zato.alerts_tab.hidden_cells(item);

    if(include_tr) {
        row += '</tr>';
    }

    return row;
}

// /////////////////////////////////////////////////////////////////////////////

$.fn.zato.outgoing.llm.delete_ = function(id) {
    $.fn.zato.data_table.delete_(id, 'td.item_id_',
        'Outgoing LLM connection `{0}` deleted',
        'Are you sure you want to delete outgoing LLM connection `{0}`?');
}
