
// Dashboard kit - the chips of a form's select. A security definition has the chip of its type
// before its name, in the rows of the menu and in the input, and a picked handler has the chip
// of its type in the input, with the version of a workflow dimmed after the workflow's name.
// Loaded after dashboard-kit/select.js and before dashboard-kit/native-select.js.

(function() {
    var ns = $.fn.zato.dashboard_kit;
    var select = ns.select;

    select.native_chips = {};

    select.native_chips.config = {

        // The class of a chip, followed by the chip's tone
        chip_class: 'dashboard-select-chip',

        // The input while a chip stands before its text
        chipped_class: 'dashboard-native-select-chipped',

        // The text shown dimmed after the input's text, and the room between the two
        detail_class: 'dashboard-native-select-detail',
        detail_gap_px: 6,

        // The attribute of an option with the text shown dimmed after its label
        detail_attribute: 'data-detail',

        // The value of an option for a security definition is its type, this separator and its ID,
        // and its text may start with the name of the type and this separator
        security_separator: '/',

        // The value of the option of no security definition
        no_security_value: 'ZATO_NONE',

        // The types of security definitions - the name each one's options may start with,
        // what its chip says and the tone of the chip
        security_types: {
            apikey:     {type_name: 'API key',           chip: 'API key',      tone: 'apikey'},
            basic_auth: {type_name: 'Basic Auth',        chip: 'Basic Auth',   tone: 'basic-auth'},
            mtls:       {type_name: 'mTLS',              chip: 'mTLS',         tone: 'mtls'},
            ntlm:       {type_name: 'NTLM',              chip: 'NTLM',         tone: 'ntlm'},
            oauth:      {type_name: 'Bearer token',      chip: 'Bearer token', tone: 'bearer-token'},
            spnego:     {type_name: 'Kerberos (SPNEGO)', chip: 'Kerberos',     tone: 'kerberos'},
            wss:        {type_name: 'WS-Security',       chip: 'WS-Security',  tone: 'wss'}
        },

        // The chip of the option of no security definition
        no_security: {chip: 'Unprotected', tone: 'unprotected'},

        // The attribute of a handler's option with the type of the handler,
        // and the chip of each type of handler
        type_attribute: 'data-type',
        handler_types: {
            service:  {chip: 'Service',  tone: 'handler'},
            workflow: {chip: 'Workflow', tone: 'handler'}
        }
    };

    // The canvas the width of the input's text is measured on
    var measure_canvas = document.createElement('canvas');

    // ////////////////////////////////////////////////////////////////////////

    /* The chip of the security definition an option stands for and the name the option is shown with,
       or null for an option that is not a security definition */
    select.native_chips.security_of = function(option) {
        var config = select.native_chips.config;

        // The option of no security definition has a chip of its own and is named by its text
        if (option.value === config.no_security_value) {
            var unprotected = {kind: config.no_security, name: option.text};
            return unprotected;
        }

        var separator_idx = option.value.indexOf(config.security_separator);

        if (separator_idx === -1) {
            return null;
        }

        var type = option.value.substring(0, separator_idx);

        if (!Object.prototype.hasOwnProperty.call(config.security_types, type)) {
            return null;
        }

        // The text names the type before the definition, which the chip names instead
        var security_type = config.security_types[type];
        var name = option.text;
        var type_prefix = security_type.type_name + config.security_separator;

        if (name.indexOf(type_prefix) === 0) {
            name = name.substring(type_prefix.length);
        }

        var out = {kind: security_type, name: name};
        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The chip of the handler an option stands for, or null for an option that is not a handler */
    select.native_chips.handler_of = function(option) {
        var config = select.native_chips.config;
        var type = option.getAttribute(config.type_attribute);

        if (type === null) {
            return null;
        }

        var out = config.handler_types[type];
        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    select.native_chips.make_chip = function(kind) {
        var config = select.native_chips.config;

        var out = document.createElement('span');
        out.className = config.chip_class + ' ' + config.chip_class + '-' + kind.tone;
        out.textContent = kind.chip;

        return out;
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The chip stands in the input, before the input's text, and a null chip takes it away */
    select.native_chips.show_chip = function(input, kind) {
        var config = select.native_chips.config;
        var host = input.parentNode;
        var existing = host.querySelector('.' + config.chip_class);

        if (existing !== null) {
            host.removeChild(existing);
        }

        input.classList.toggle(config.chipped_class, kind !== null);

        if (kind !== null) {
            var chip = select.native_chips.make_chip(kind);
            host.appendChild(chip);
        }
    };

    // ////////////////////////////////////////////////////////////////////////

    /* The detail stands dimmed after the input's text, in the input's font, and a null detail takes it away.
       The input's text is measured rather than laid out, so a form that is still hidden places it as well. */
    select.native_chips.show_detail = function(input, text) {
        var config = select.native_chips.config;
        var host = input.parentNode;
        var existing = host.querySelector('.' + config.detail_class);

        if (existing !== null) {
            host.removeChild(existing);
        }

        if (text === null) {
            return;
        }

        var style = window.getComputedStyle(input);
        var context = measure_canvas.getContext('2d');
        context.font = style.fontStyle + ' ' + style.fontWeight + ' ' + style.fontSize + ' ' + style.fontFamily;

        var text_width = context.measureText(input.value).width;
        var left = parseFloat(style.borderLeftWidth) + parseFloat(style.paddingLeft) + text_width + config.detail_gap_px;

        var detail = document.createElement('span');
        detail.className = config.detail_class;
        detail.textContent = text;
        detail.style.left = left + 'px';
        detail.style.fontFamily = style.fontFamily;
        detail.style.fontSize = style.fontSize;

        host.appendChild(detail);
    };

    // ////////////////////////////////////////////////////////////////////////
})();
