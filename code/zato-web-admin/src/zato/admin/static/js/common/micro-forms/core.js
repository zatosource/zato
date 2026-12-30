// Micro-forms - the popover forms of a few fields that open off a link or
// a chip and read and write the hidden inputs of the page's own Django form.
//
// A micro-form is a tippy popover wearing the shared popup chrome - the dark
// draggable header, the sandy body - with its fields under the header and
// a buttons row at the end. Wizards open them off their summary links,
// listing pages off their inline-edit links, dialog tabs off the summary
// links of their decision lines. The look is static/css/shared/micro-forms.css,
// loaded next to shared/popup.css, and a host tunes it through the
// --micro-form-* tokens under the popupClass it passes to setup.
//
// Each micro-form is described by a descriptor - a list of pages, each page
// a list of entries. An entry is either one field spec, shown on its own
// line, or a list of field specs, shown side by side in one row. A field
// spec points at one of the hidden Django form inputs by name, so opening
// a micro-form seeds its inputs from the form and pressing OK writes the
// answers back. Selects clone their choices from the underlying Django
// select, which keeps the popover and the matching full-page editor on the
// same single list of options.
//
// A spec's keys: field (the Django form field name), label, kind - one of
// text, number, select, checkbox or a kind the host registered - plus the
// optional unitField, width, placeholder, hint and labelAbove, for a
// number that takes a fraction, fractional with the step it goes by, and
// for a number that goes below the default lowest value, min.
//
// A descriptor's keys: title, pages, plus the optional width (a CSS width
// for the popover) and fitContent (a popover as wide as its content).
//
// A registered kind that styles its own controls puts the class
// micro-form-field-own on the row it builds into. A menu such a kind opens
// outside of the popover is matched by config.menuSelector.
//
// The engine is in four files, loaded in this order: micro-forms/core.js
// (this file - the defaults, setup and the pages), micro-forms/popover.js
// (the tippy popover, its closing and dragging), micro-forms/fields.js
// (the header, the help badge and the field rows) and micro-forms/resize.js
// (the corner grip and the size a form is kept at, next to
// shared/micro-forms-resize.css).
//
// ---------------------------------------------------------------
// How to use
// ---------------------------------------------------------------
//
// The host hands itself over, a wizard after its core.setup ran:
//
//      $.fn.zato.micro_forms.setup(wizard, {
//          popupClass: 'wizard-micro-form',
//          descriptors: {
//              'logging': {
//                  title: 'Logging and errors',
//                  pages: [[
//                      {field: 'logging_level', label: 'Log level', kind: 'select'}
//                  ]]
//              }
//          }
//      });
//
// Field kinds beyond the built-in ones come from the host:
//
//      wizard.forms.registerKind('securityList', {
//          build: function(fieldSpec, row) { ... },
//          save: function(popper, fieldSpec) { ... }
//      });
//
// setup installs on host.forms: config, descriptors, registerKind,
// showTippy, close, buildTitle, buildHelpBadge, initHelp, helpDescriptions,
// inputId, open, plus the internal builders the host's own popovers may reuse.
//
// ---------------------------------------------------------------
// The host contract
// ---------------------------------------------------------------
//
// setup asks its host for config.idPrefix, field(name) returning the jQuery
// input of a Django form field, helpDescriptions() returning the per-input
// help texts, an empty forms object to install into and, unless the host
// says otherwise, a review to refresh - so any page with a few hidden inputs
// can host one of these popovers. A page that is not a wizard hands over
// onDone, what accepting the last page comes to, and turns on showCancel
// when its popover is the whole of the save. A page whose save can be refused
// hands over onAccept instead of onDone - it receives the button that accepts
// the last page and the popover stays open until the page closes it:
//
//      $.fn.zato.micro_forms.setup(host, {
//          descriptors: {'routing': sharedDescriptor},
//          popupClass: 'schedule-micro-form',
//          showCancel: true,
//          doneLabel: 'Save',
//          onDone: host.save
//      });
//
// The popover's id is idPrefix + '-popup' and each input's id is
// idPrefix + '-tippy-' + field, which is what a host's help descriptions
// are keyed by.

(function($) {

// ////////////////////////////////////////////////////////////////////////

var microForms = $.fn.zato.micro_forms;

// ////////////////////////////////////////////////////////////////////////

microForms.defaults = {

    // The tippy theme all the micro-forms share
    theme: 'micro-form',

    // How wide a popover may grow, and the cap of one sized to its content
    maxWidth: 480,
    fitMaxWidth: 'none',

    // A menu one of the popover's controls opens outside of it, and a popover of any
    // host - one may open over another, a line's popover over a popover of lines, and
    // the one below then leaves clicks into the one above and Escape to it
    menuSelector: '.zato-dropdown-menu',
    popoverSelector: '.micro-form',

    // Where a popover opens relative to its link, where it goes when it does not fit
    // there, and how close to the window's edge it is shifted to stay whole
    // Under the link, its left edge on the link's - or its right edge on the link's when there is
    // no room to the right, as under a link at the right of a popover, and over the link when
    // there is no room below
    placement: 'bottom-start',
    flipPlacements: ['bottom-end', 'top-start', 'top-end'],
    viewportPadding: 24,

    // The attribute an option of a unit select keeps its plural label in
    unitPluralAttr: 'data-plural',

    // The attribute an option of the select of a handler keeps the type of the handler in,
    // and the tag of a group of options, which a cloned select keeps
    typeAttribute: 'data-type',
    optgroupTag: 'OPTGROUP',

    // Fired on the document as a popover is dragged
    movedEvent: 'zato:popup-moved',

    // The lowest a number field goes, and the lowest a fractional one goes - 0.5 thousands is a count too
    numberMin: 1,
    fractionalMin: 0,

    // Button labels inside the popovers
    backLabel: 'Back',
    nextLabel: 'Next',
    doneLabel: 'OK',
    cancelLabel: 'Cancel',

    // Whether the last page offers a way out next to the button that accepts it
    showCancel: false,

    // Whether each label stands in a column of its own to the left of its input
    labelsLeft: false,

    // The per-field help badge label
    helpBadgeLabel: 'How does it work?',

    // Whether the popover has the How does it work? badge
    showHowItWorks: true,

    // The classes of the button that accepts a page and of the ones that do not - a host whose popovers
    // open inside a dialog gives both an empty string, so the buttons wear the dialog's own look
    doneButtonClass: 'action-button',
    otherButtonClass: 'secondary-button',

    // Which side of a field its help tooltip opens on - several fields share one
    // row, so a tooltip on the left would cover the neighbor and above the field
    // nothing is in the way, which is why top is the default. A host whose rows
    // are short enough says left instead.
    helpPlacement: 'top',

    // The classes of the host's own put on every popover it opens, separated by spaces
    popupClass: ''
};

// ////////////////////////////////////////////////////////////////////////

microForms.setup = function(host, config) {

    var forms = host.forms;
    var idPrefix = host.config.idPrefix;

    forms.config = $.extend({}, microForms.defaults, {

        // One popover is open at a time, so one id serves them all
        helpBadgeId: idPrefix + '-popup-how-it-works',
        popupId: idPrefix + '-popup'

    }, config);

    forms.descriptors = config.descriptors ? config.descriptors : {};

    // What accepting the last page comes to, once the answers are back in the form
    forms.onDone = config.onDone ? config.onDone : function() {
        host.review.refreshSummaries();
    };

    // What accepting the last page comes to when the host closes the popover by itself, if it does
    forms.onAccept = config.onAccept ? config.onAccept : null;

    // The currently open popover, if any
    forms._instance = null;

    // The input the next popover puts the cursor into, when the caller named one
    forms._focusInputId = null;

    // The field kinds the instance registered on top of the built-in ones
    forms._kinds = {};

// ////////////////////////////////////////////////////////////////////////

    // Adds an instance-specific field kind - build makes the row's DOM,
    // save writes the row's answers back on OK.
    forms.registerKind = function(kindName, kindHandler) {
        forms._kinds[kindName] = kindHandler;
    };

// ////////////////////////////////////////////////////////////////////////

    // The id a micro-form input derives from the field it mirrors
    forms.inputId = function(fieldName) {
        var out = idPrefix + '-tippy-' + fieldName;
        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // What one field is called where it is edited. A field no popover contains is named by
    // whoever asks for it instead.
    forms.fieldLabel = function(fieldName) {

        var out = '';

        for(var descriptorName in forms.descriptors) {

            var pages = forms.descriptors[descriptorName].pages;

            for(var pageIdx = 0; pageIdx < pages.length; pageIdx++) {

                var page = pages[pageIdx];

                for(var entryIdx = 0; entryIdx < page.length; entryIdx++) {

                    // An entry is either one field or a row of them shown side by side
                    var entry = page[entryIdx];
                    var specList = entry.length ? entry : [entry];

                    for(var specIdx = 0; specIdx < specList.length; specIdx++) {

                        var spec = specList[specIdx];

                        // A field carrying a unit is edited under one label with it
                        if(spec.field === fieldName || spec.unitField === fieldName) {
                            out = spec.label;
                        }
                    }
                }
            }
        }

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // The help texts a page keeps under its Django field ids, said again under the
    // ids the popover inputs take.
    forms.helpDescriptions = function(shared) {

        var out = $.extend({}, shared);

        for(var key in shared) {
            if(key.indexOf('id_') === 0) {
                out[forms.inputId(key.substring(3))] = shared[key];
            }
        }

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    microForms.installPopover(host, forms);
    microForms.installFields(host, forms);
    microForms.installResize(host, forms);

// ////////////////////////////////////////////////////////////////////////

    // The flat list of field specs on a page - row entries contribute
    // each of their fields.
    forms._pageFieldList = function(page) {

        var out = [];

        for(var entryIdx = 0; entryIdx < page.length; entryIdx++) {
            var entry = page[entryIdx];

            if(Array.isArray(entry)) {
                out = out.concat(entry);
            }
            else {
                out.push(entry);
            }
        }

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // Marks each required field of one rendered page that is empty. Returns whether all of them have a value.
    forms._checkRequired = function(popper, page) {

        var pageFields = forms._pageFieldList(page);
        var out = true;

        for(var fieldIdx = 0; fieldIdx < pageFields.length; fieldIdx++) {
            var fieldSpec = pageFields[fieldIdx];

            if(!fieldSpec.required) {
                continue;
            }

            var input = popper.querySelector('#' + forms.inputId(fieldSpec.field));
            $.fn.zato.remove_css_attention(input);

            if(input.value === '') {
                $.fn.zato.draw_attention_to(input);
                out = false;
            }
        }

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // Writes the answers of one rendered page back into the Django form.
    forms._savePage = function(popper, page) {

        var pageFields = forms._pageFieldList(page);

        for(var fieldIdx = 0; fieldIdx < pageFields.length; fieldIdx++) {
            var fieldSpec = pageFields[fieldIdx];

            // A registered kind knows how to save itself ..
            var kindHandler = forms._kinds[fieldSpec.kind];
            if(kindHandler) {
                kindHandler.save(popper, fieldSpec);
                continue;
            }

            // .. everything else maps straight onto a form field.
            var input = popper.querySelector('#' + forms.inputId(fieldSpec.field));
            var formField = host.field(fieldSpec.field);

            if(fieldSpec.kind === 'checkbox') {
                formField.prop('checked', input.checked);
            }

            // A select is a clone of its form field, so the same option is picked by its position,
            // which tells apart two options of the same value
            else if(fieldSpec.kind === 'select') {
                formField.prop('selectedIndex', input.selectedIndex);
            }
            else {
                formField.val(input.value);
            }

            if(fieldSpec.unitField) {
                var unitInput = popper.querySelector('#' + forms.inputId(fieldSpec.unitField));
                host.field(fieldSpec.unitField).val(unitInput.value);
            }
        }
    };

// ////////////////////////////////////////////////////////////////////////

    // Opens the named micro-form anchored to the given element. The optional
    // focusFieldName says which input takes the cursor once the popover is on
    // screen - a page whose every value opens the same popover names the very
    // field that was clicked.
    forms.open = function(descriptorName, targetElement, focusFieldName) {

        var formsConfig = forms.config;
        var descriptor = forms.descriptors[descriptorName];

        forms._focusInputId = focusFieldName ? forms.inputId(focusFieldName) : null;

        var container = document.createElement('div');
        container.className = 'micro-form zato-popup';
        container.id = formsConfig.popupId;

        // The host's own classes, which are where it overrides the micro-form
        // tokens - the popover is appended to document.body, so no container
        // of the host's page is above it
        if(formsConfig.popupClass) {
            formsConfig.popupClass.split(' ').forEach(function(className) {
                container.classList.add(className);
            });
        }

        if(formsConfig.labelsLeft) {
            container.classList.add('micro-form-labels-left');
        }

        // A form with a width of its own is exactly that wide ..
        var maxWidth = formsConfig.maxWidth;

        if(descriptor.width) {
            container.style.width = descriptor.width;
            container.style.maxWidth = descriptor.width;
            maxWidth = descriptor.width;
        }

        // .. and a form sized to its content is exactly as wide as that content
        if(descriptor.fitContent) {
            container.classList.add('micro-form-fit');
            maxWidth = formsConfig.fitMaxWidth;
        }

        container.appendChild(forms.buildTitle(descriptor.title));

        var pageContainer = document.createElement('div');
        pageContainer.className = 'micro-form-body';
        container.appendChild(pageContainer);

        var pageIndex = 0;

        // The button the page is answered with, whichever page is on show at the time
        var forwardButton = null;

        // Enter answers the page the way that button does - whoever has just typed the last
        // matcher of a form is done with it and has no reason to reach for the mouse
        container.addEventListener('keydown', function(event) {

            if(event.key !== 'Enter') {
                return;
            }

            // A button answers to Enter on its own, and a multi-line field takes it as text
            var tagName = event.target.tagName;

            if(tagName === 'BUTTON' || tagName === 'TEXTAREA') {
                return;
            }

            event.preventDefault();
            forwardButton.click();
        });

        var renderPage = function() {

            pageContainer.innerHTML = '';
            var page = descriptor.pages[pageIndex];

            for(var entryIdx = 0; entryIdx < page.length; entryIdx++) {
                var entry = page[entryIdx];

                // A list entry is several fields sharing one row ..
                if(Array.isArray(entry)) {
                    var rowContainer = document.createElement('div');
                    rowContainer.className = 'micro-form-row';

                    for(var fieldIdx = 0; fieldIdx < entry.length; fieldIdx++) {
                        var rowField = forms._buildFieldRow(entry[fieldIdx]);
                        if(entry[fieldIdx].width) {
                            rowField.style.flex = '0 0 ' + entry[fieldIdx].width;
                        }
                        rowContainer.appendChild(rowField);
                    }
                    pageContainer.appendChild(rowContainer);
                }

                // .. everything else takes a line of its own.
                else {
                    var fieldRow = forms._buildFieldRow(entry);
                    if(entry.width) {
                        fieldRow.style.width = entry.width;
                    }
                    pageContainer.appendChild(fieldRow);
                }
            }

            var buttons = document.createElement('div');
            buttons.className = 'micro-form-buttons';

            // The per-field help sits to the left of the buttons ..
            if(formsConfig.showHowItWorks) {
                buttons.appendChild(forms.buildHelpBadge());
            }

            // .. multi-page micro-forms navigate with Back and Next ..
            if(pageIndex > 0) {
                var backButton = document.createElement('button');
                backButton.type = 'button';
                backButton.className = formsConfig.otherButtonClass;
                backButton.textContent = formsConfig.backLabel;

                backButton.addEventListener('click', function() {
                    forms._savePage(pageContainer, descriptor.pages[pageIndex]);
                    pageIndex--;
                    renderPage();
                });
                buttons.appendChild(backButton);
            }

            var hasMorePages = pageIndex < descriptor.pages.length - 1;

            // .. a popover that saves by itself lets the reader leave it alone,
            // nothing being written back until the button next to this one is pressed ..
            if(formsConfig.showCancel && !hasMorePages) {
                var cancelButton = document.createElement('button');
                cancelButton.type = 'button';
                cancelButton.className = formsConfig.otherButtonClass;
                cancelButton.textContent = formsConfig.cancelLabel;

                cancelButton.addEventListener('click', function() {
                    forms.close();
                });
                buttons.appendChild(cancelButton);
            }

            forwardButton = document.createElement('button');
            forwardButton.type = 'button';
            forwardButton.className = formsConfig.doneButtonClass;
            forwardButton.textContent = hasMorePages ? formsConfig.nextLabel : formsConfig.doneLabel;

            forwardButton.addEventListener('click', function() {

                // A page with a required field left empty stays open
                if(!forms._checkRequired(pageContainer, descriptor.pages[pageIndex])) {
                    return;
                }

                forms._savePage(pageContainer, descriptor.pages[pageIndex]);

                if(hasMorePages) {
                    pageIndex++;
                    renderPage();
                }

                // .. a host that saves by itself closes the popover once its save is confirmed ..
                else if(forms.onAccept !== null) {
                    forms.onAccept(forwardButton);
                }

                // .. and the last button writes everything back and closes the popover.
                else {
                    forms.close();
                    forms.onDone();
                }
            });
            buttons.appendChild(forwardButton);

            pageContainer.appendChild(buttons);

            // Each render brings a fresh badge, so its help needs rewiring -
            // before the first show the popover is not attached yet and the
            // wiring happens right after showTippy instead
            forms.initHelp(container);

            // A page rendered into a popover already on show locks its unit selects now,
            // the first page does so right after showTippy
            if(container.isConnected) {
                forms.lockUnitWidths(container);
            }
        };

        renderPage();

        // A form left at a size of its own opens at that size, however wide that is,
        // and one never resized opens at the size its descriptor gives it, if any
        var sizeKey = forms.sizeKey(descriptorName);

        if(forms.restoreSize(container, sizeKey)) {
            maxWidth = formsConfig.fitMaxWidth;
        }
        else if(descriptor.size) {
            forms.applySize(container, descriptor.size.width, descriptor.size.height);
            maxWidth = formsConfig.fitMaxWidth;
        }

        // A form with something to put away once it is gone says so in its descriptor ..
        var onHidden = null;

        if(descriptor.onClose) {
            onHidden = descriptor.onClose;
        }

        // .. and so does a floating one, which opens off a point of the window rather
        // than at its link - the point its descriptor names, or the middle of the
        // window - and where it was last dragged to after that, kept under a key of its own
        var positionKey = null;
        var openAt = null;

        if(descriptor.floating) {
            positionKey = forms.positionKey(descriptorName);

            if(descriptor.openAt) {
                openAt = descriptor.openAt;
            }
        }

        var instance = forms.showTippy(targetElement, container, onHidden, maxWidth, positionKey, openAt);
        forms.initHelp(container);
        forms.lockUnitWidths(container);
        forms.makeResizable(instance, sizeKey);
    };

// ////////////////////////////////////////////////////////////////////////

};

// ////////////////////////////////////////////////////////////////////////

})(jQuery);
