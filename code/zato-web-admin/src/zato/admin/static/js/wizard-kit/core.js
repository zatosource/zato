// Wizard kit - the step engine and page state machine every multi-step
// wizard shares.
//
// A wizard page is one dashboard card holding a step strip, one body per
// step, a review on the last step and a footer with Back, Next and Cancel.
// The rendered Django form is the single source of every field's value -
// whatever a wizard shows on its steps reads from and writes back into the
// form, so the payload posted on Finish is exactly what the matching
// full-page editor would post.
//
// ---------------------------------------------------------------
// How to use
// ---------------------------------------------------------------
//
// An instance module hands its own namespace over to setup, together with
// a config object - setup installs the generic machinery onto the
// namespace and the instance adds its specifics around it:
//
//      var wizard = $.fn.zato.channel.hl7.mllp.wizard;
//
//      $.fn.zato.wizard_kit.core.setup(wizard, {
//          idPrefix: 'mllp-wizard',
//          formSelector: '#create-form',
//          stepCount: 3,
//          requiredFields: ['name', 'service'],
//          helpRowSelector: '.dashboard-card-header, .wizard-name-row',
//          nameUnique: {source: 'generic_connection', field: 'name',
//              filterName: 'type_', filterValue: 'channel-hl7-mllp'},
//          onInit: function() { /* wire instance controls */ },
//          beforeSave: function(form) { /* write hidden fields */ }
//      });
//
// The config keys:
//
//      idPrefix       - every element id on the page starts with it, see
//                       the element contract below
//      formSelector   - the form that Finish posts
//      stepCount      - how many steps the wizard has
//      fieldPrefix    - optional, in front of Django field ids, e.g. 'edit-'
//      nameField      - the field the header badge mirrors, 'name' by default
//      requiredFields - fields that must not be empty on submit
//      helpRowSelector- optional, the rows the page-wide "How does it work?"
//                       badge walks through
//      nameUnique     - optional, a live uniqueness check for the name -
//                       {source, field, filterName, filterValue}
//      onInit         - optional, instance wiring run during init
//      beforeSave     - optional, runs before validation on Finish, e.g. to
//                       serialize rows into hidden fields - returning false
//                       stops the save, the instance having said why itself
//      missingTargets - optional, where each required field is read on the
//                       review and answered on its step, keyed by field name -
//                       {group, label, anchorSelector}, see below
//      missingExtra   - optional, the questions still open that are not one
//                       empty field, each of them the same entry with its
//                       label and anchorSelector spelled out
//      finishLabel    - optional, what the button on the last step says,
//                       named after the action it performs
//      nextLabel      - optional, the defaults below cover it
//
// A required field left empty is marked by the shared validator a save runs
// first, $.fn.zato.is_form_valid, the very one every form on the dashboard is
// submitted through - the frame, the honey and the message are the same there
// as anywhere else. What the kit adds around it is the row asking the question,
// the review reading them all and the step a refused save goes to.
//
// A missingTargets entry says where an unanswered question is read and where
// it is answered:
//
//      group          - the label of the review group the field is read in,
//                       one of those review.render passes to renderGroups
//      label          - optional, what the field is called - by default the
//                       label of the micro-form input it is edited in
//      anchorSelector - optional, the row a refused save marks and scrolls
//                       to, e.g. the line opening the popover holding the
//                       field - by default the field's own row
//
// Which step an answer is given on is not declared - the kit reads it off
// the step body the anchor sits in.
//
// The element contract - ids derived from idPrefix, all required:
//
//      #<idPrefix>              - the card, also the help badge's div
//      #<idPrefix>-steps        - the step strip, tabs have .wizard-step
//                                 and a data-step attribute
//      #<idPrefix>-step-body-N  - one body per step, N counted from 0
//      #<idPrefix>-name-badge   - the header badge mirroring the name
//      #<idPrefix>-back, -next, -cancel, -save - the footer, with Back
//                       rendered disabled, the first step having nothing
//                       behind it, Save rendered hidden, a create being a walk
//                       that ends in one, and Cancel a link, leaving being no
//                       action of the page's own. An edit hides Back and Next
//                       and moves Save into the middle they leave, so every
//                       step is saved from where it is, and it drops the
//                       review step's tab. While a save runs, a spinner the
//                       kit hangs off the right edge of the footer's middle,
//                       out of the flow, turns beside the button the save was
//                       asked for through, and a save that went through leaves for
//                       the list page with the saved row highlighted. One
//                       that did not says so in a tooltip beside that button,
//                       and Enter anywhere in the form does what that
//                       button does.
//      #<idPrefix>-how-it-works - the page-wide help badge
//      #<idPrefix>-review       - where the review step renders
//
// The instance contract - the namespace must provide:
//
//      wizard.helpDescriptions()       - the help texts for every badge
//      wizard.review.render()          - renders the review step
//      wizard.review.refreshSummaries()- recomputes the card summaries
//
// setup(wizard, config) installs on the namespace: config, state, field,
// fieldSelector, init, goToStep, save, reveal, pulsate, missingList,
// checkMissing, updateNameBadge, initNameBadge, onNameCheckResult.
// The page then calls wizard.init({list_url: ...}) when the DOM is ready.
//
// The init options:
//
//      list_url       - where the link closing the form goes back to, and
//                       where a save that went through redirects to, with
//                       the saved row's id appended as the highlight
//                       parameter, with or without a query string of its own
//      is_edit        - whether the page was opened on an object that
//                       already exists

(function($) {

// ////////////////////////////////////////////////////////////////////////

var kit = $.fn.zato.wizard_kit;
kit.core = {};

// ////////////////////////////////////////////////////////////////////////

// The defaults every wizard shares - the instance config overrides them
kit.core.defaults = {

    // The footer button labels. The last step is where the wizard does what
    // it was opened for, so an instance names that.
    finishLabel: 'Finish',
    nextLabel: 'Next',

    // The field the header badge mirrors
    nameField: 'name',

    // How an element a refused save waits for is brought into view
    scrollBehavior: 'smooth',
    scrollBlock: 'center',

    // What a step's row holding an answer still waited for is marked with
    missingClass: 'wizard-missing',

    // .. and what each of them pulses with, the shared honey pulse of style.css
    pulsateClass: 'pulsate',

    // Which row that is, for a field whose target names no anchor of its own
    missingRowSelector: '.wizard-name-row, .wizard-field-row, .decision-line, .wizard-toggle-row',

    // The spinner turning beside the button while a save runs - the very image
    // the Check for updates button on the updates page spins
    spinnerSrc: '/static/gfx/spinner.svg',
    spinnerClass: 'wizard-save-spinner',
    spinnerActiveClass: 'active',

    // How long that spinner stays on screen at a minimum, so a fast save does not
    // make it a barely visible blip - the same lead the updates page's own save has
    saveSpinnerMinMs: 500,

    // The query parameter the list page highlights the saved row through
    highlightParam: 'highlight'
};

// ////////////////////////////////////////////////////////////////////////

kit.core.setup = function(wizard, config) {

    wizard.config = $.extend({}, kit.core.defaults, config);

    // The kit's own state keys join whatever the instance seeded
    wizard.state = $.extend({

        // Which step is on screen
        currentStep: 0,

        // Where the list page is
        listUrl: '',

        // Whether the page opened on an object that already exists
        isEdit: false,

        // Whether the last uniqueness check found the name already taken
        isNameTaken: false

    }, wizard.state);

    var idPrefix = wizard.config.idPrefix;

// ////////////////////////////////////////////////////////////////////////

    // Where one field of the rendered Django form is. The shared helpers that
    // mark a field required or check it for uniqueness take a selector rather
    // than an element, which is why this is exposed next to wizard.field.
    wizard.fieldSelector = function(name) {
        var fieldPrefix = wizard.config.fieldPrefix ? wizard.config.fieldPrefix : '';
        var out = '#id_' + fieldPrefix + name;
        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // The one accessor into the rendered Django form
    wizard.field = function(name) {
        var out = $(wizard.fieldSelector(name));
        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    wizard.init = function(options) {

        var wizardConfig = wizard.config;

        wizard.state.listUrl = options.list_url;
        wizard.state.isEdit = options.is_edit;

        // Mark the fields that must not be empty ..
        for(var fieldIdx = 0; fieldIdx < wizardConfig.requiredFields.length; fieldIdx++) {
            $.fn.zato.data_table.set_field_required(wizard.fieldSelector(wizardConfig.requiredFields[fieldIdx]));
        }

        // .. the instance wires its own controls ..
        if(wizardConfig.onInit) {
            wizardConfig.onInit();
        }

        // .. a live uniqueness indicator for the name, with the name badge
        // in the header following the checks ..
        if(wizardConfig.nameUnique) {
            var unique = wizardConfig.nameUnique;
            $.fn.zato.validate_unique(wizard.fieldSelector(wizardConfig.nameField), unique.source, unique.field,
                {filter_name: unique.filterName, filter_value: unique.filterValue}, wizard.onNameCheckResult);
        }

        // .. the header badge mirrors the name and edits it in place ..
        wizard.initNameBadge();

        // .. the per-field help badge in the footer - each popover
        // micro-form additionally wires a badge of its own when it opens ..
        if(wizardConfig.helpRowSelector) {
            $.fn.zato.how_it_works.init({
                badgeId: idPrefix + '-how-it-works',
                divId: '#' + idPrefix,
                fieldSelector: wizardConfig.helpRowSelector,

                // The card has empty margin on its left, so the tooltips go
                // there instead of covering the rows above the described field
                placement: 'left',
                descriptions: wizard.helpDescriptions()
            });
        }

        // .. the tabs jump straight to their step ..
        $('#' + idPrefix + '-steps .wizard-step').on('click', function() {
            wizard.goToStep(parseInt($(this).attr('data-step')));
        });

        // .. the footer buttons ..
        $('#' + idPrefix + '-back').on('click', function() {
            wizard.goToStep(wizard.state.currentStep - 1);
        });

        $('#' + idPrefix + '-next').on('click', function() {
            var isLastStep = wizard.state.currentStep === wizardConfig.stepCount - 1;
            if(isLastStep) {
                wizard.save();
            }
            else {
                wizard.goToStep(wizard.state.currentStep + 1);
            }
        });

        $('#' + idPrefix + '-cancel').on('click', function() {
            window.location.href = wizard.state.listUrl;
        });

        $('#' + idPrefix + '-save').on('click', function() {
            wizard.save();
        });

        // .. Enter does what the button ending the step does, so a page filled in from the
        // keyboard is finished from the keyboard - it saves an edit, each step of one being
        // saved from where it stands, and it walks a create on to the step after this one,
        // the last of them being where a create saves ..
        $(wizardConfig.formSelector).on('keydown', function(event) {

            if(event.key !== 'Enter') {
                return;
            }

            // A button answers Enter on its own and a multi-line field takes it as text ..
            var tagName = event.target.tagName;

            if(tagName === 'BUTTON' || tagName === 'TEXTAREA') {
                return;
            }

            // .. and a select's trigger answers it with the option of its menu, which is
            // an answer to that field rather than to the step it sits on ..
            if($(event.target).closest($.fn.zato.dashboard_kit.select.native.config.trigger_selector).length) {
                return;
            }

            // .. and nothing here is submitted by the browser, every button on the page
            // being a plain one, so the key is answered in full right here.
            event.preventDefault();

            if(wizard.state.isEdit) {
                wizard.save();
            }
            else {
                $('#' + idPrefix + '-next').click();
            }
        });

        // An edit is not a walk from one end to the other - each step stands on its own,
        // is reached from the step strip and is saved from where it is, so the walk's
        // buttons come off the footer and Save takes the middle they leave, which is
        // where the one action an edit has belongs.
        if(wizard.state.isEdit) {
            $('#' + idPrefix + '-back').prop('hidden', true);
            $('#' + idPrefix + '-next').prop('hidden', true);
            $('#' + idPrefix + '-save').prop('hidden', false);
            $('#' + idPrefix + ' .wizard-footer-center').append($('#' + idPrefix + '-save'));

            // .. and the review is where a create looks over what it is about to make,
            // which an edit has in front of it already, so its step is not offered.
            var reviewStep = wizardConfig.stepCount - 1;
            $('#' + idPrefix + '-steps .wizard-step[data-step="' + reviewStep + '"]').prop('hidden', true);
        }

        // .. the spinner a running save turns goes last in the footer's middle, which puts
        // it to the right of the button a save is asked for through - Next on a create,
        // Save on an edit - and it is positioned out of the flow, so the buttons stay put ..
        var spinner = $('<img>', {
            'src': wizardConfig.spinnerSrc,
            'class': wizardConfig.spinnerClass
        });
        $('#' + idPrefix + ' .wizard-footer-center').append(spinner);

        // .. the name badge follows the name as the user types ..
        wizard.field(wizardConfig.nameField).on('input', function() {
            wizard.state.isNameTaken = false;
            wizard.updateNameBadge();
        });

        // .. show the first step ..
        wizard.review.refreshSummaries();
        wizard.goToStep(0);

        // .. and fade the page in.
        $.fn.zato.dashboard_kit.reveal();
    };

// ////////////////////////////////////////////////////////////////////////

    // The badge and the inline-edit form take turns owning the badge's tippy
    // slot - the form destroys whatever tooltip it finds there when it opens.
    // This puts a fresh verdict tooltip back in the slot, unless the form is
    // on screen right now, in which case the slot is its.
    wizard._ensureNameBadgeTippy = function() {

        var badge = document.getElementById(idPrefix + '-name-badge');

        if(badge._tippy) {
            if(badge._tippy.isNameVerdict) {
                return badge._tippy;
            }
            if(badge._tippy.state.isVisible) {
                return null;
            }
            badge._tippy.destroy();
        }

        var instance = tippy(badge, {
            content: '',
            allowHTML: true,
            theme: 'dark',
            arrow: true,
            placement: 'bottom'
        });

        instance.isNameVerdict = true;

        var out = instance;
        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // The name badge in the header - it mirrors the name field on every
    // step, turns red when the uniqueness check finds the name taken and
    // opens the shared inline-edit form when clicked.
    wizard.updateNameBadge = function() {

        var badge = $('#' + idPrefix + '-name-badge');
        var name = wizard.field(wizard.config.nameField).val().trim();
        var isTaken = wizard.state.isNameTaken;

        badge.prop('hidden', !name);
        badge.text(isTaken ? 'Already taken: ' + name : name);
        badge.toggleClass('wizard-badge-alert', isTaken);

        // The hover tooltip follows the check's verdict
        var verdictTippy = wizard._ensureNameBadgeTippy();
        if(verdictTippy) {
            verdictTippy.setContent(isTaken ? 'This name is already taken' : 'Name is available');
        }
    };

// ////////////////////////////////////////////////////////////////////////

    // Invoked by the shared uniqueness validator each time a check completes.
    wizard.onNameCheckResult = function(exists) {
        wizard.state.isNameTaken = exists;
        wizard.updateNameBadge();
    };

// ////////////////////////////////////////////////////////////////////////

    wizard.initNameBadge = function() {

        var wizardConfig = wizard.config;

        $('#' + idPrefix + '-name-badge').on('click', function() {
            var badge = this;

            $.fn.zato.inline_edit.form_tippy({
                link_elem: badge,
                title: 'Name',
                input_width: '18em',
                rows: [
                    {name: 'name', label: 'Name', value: wizard.field(wizardConfig.nameField).val()}
                ],
                validate: function(values) {
                    if(!values.name) {
                        return 'This field is required: Name';
                    }
                    return '';
                },
                on_submit: function(values) {

                    // Writing through the field runs everything the field's
                    // own input event runs - the badge, the Next button and
                    // the debounced uniqueness check.
                    wizard.field(wizardConfig.nameField).val(values.name);
                    wizard.field(wizardConfig.nameField).trigger('input');

                    // The review step renders once, on entry - an edit made
                    // while it is on screen has to re-render it by hand.
                    if(wizard.state.currentStep === wizardConfig.stepCount - 1) {
                        wizard.review.render();
                    }
                }
            });

            // The edit form just took over the badge's tippy slot - once it
            // is fully gone, however it was dismissed, the verdict tooltip
            // is due back in, which updateNameBadge takes care of.
            var formInstance = badge._tippy;
            if(formInstance && !formInstance.isNameVerdict) {
                formInstance.setProps({
                    onHidden: function() {
                        wizard.updateNameBadge();
                    }
                });
            }
        });

        wizard.updateNameBadge();
    };

// ////////////////////////////////////////////////////////////////////////

    // Brings one element into view without a jump, which is how a refused save
    // shows the first of the answers it is waiting for
    wizard.reveal = function(element) {

        var wizardConfig = wizard.config;

        element.scrollIntoView({behavior: wizardConfig.scrollBehavior, block: wizardConfig.scrollBlock});
    };

// ////////////////////////////////////////////////////////////////////////

    // Pulses everything asking to be looked at, the ones off screen included -
    // whoever scrolls down finds them already saying so.
    wizard.pulsate = function(elements) {

        var pulsateClass = wizard.config.pulsateClass;

        // Reflowing between the class removal and the re-add restarts the
        // animation, so a second refused save says it again
        elements.removeClass(pulsateClass);
        void document.body.offsetWidth;
        elements.addClass(pulsateClass);
    };

// ////////////////////////////////////////////////////////////////////////

    // Which step an answer is given on - the body holding the row it is given
    // in. A field edited in a popover is answered where the popover opens, so
    // the row that opens it is what is asked about, not the hidden input.
    wizard._missingStep = function(anchor) {

        var out = 0;

        for(var bodyIdx = 0; bodyIdx < wizard.config.stepCount; bodyIdx++) {
            var body = $('#' + idPrefix + '-step-body-' + bodyIdx);
            if(body.find(anchor).length) {
                out = bodyIdx;
            }
        }

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // One question the wizard cannot be saved without an answer to - what it
    // is called, the review section it is read in, and where it is answered.
    wizard._missingEntry = function(fieldName, target) {

        var wizardConfig = wizard.config;

        var label = target.label;
        if(!label) {
            label = wizard.forms.fieldLabel(fieldName);
        }

        // A field the target says nothing about is asked for on its own row
        var anchor = $(target.anchorSelector);
        if(!anchor.length) {
            anchor = wizard.field(fieldName).closest(wizardConfig.missingRowSelector);
        }

        // A row asks its question in its label, so that is the cell that pulses -
        // a row with no label of its own pulses whole
        var cell = anchor.find('label').first();
        if(!cell.length) {
            cell = anchor;
        }

        var out = {
            label: label,
            group: target.group,
            step: wizard._missingStep(anchor),
            anchor: anchor,
            cell: cell
        };

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // Every such question still open - the required fields left empty, then
    // whatever the instance asks beyond them. The review says so in place and
    // a refused save goes to the first of them, both reading this.
    wizard.missingList = function() {

        var wizardConfig = wizard.config;
        var targets = wizardConfig.missingTargets;
        var out = [];

        if(targets) {
            for(var fieldIdx = 0; fieldIdx < wizardConfig.requiredFields.length; fieldIdx++) {

                var fieldName = wizardConfig.requiredFields[fieldIdx];
                var target = targets[fieldName];

                if(!target) {
                    continue;
                }

                if(wizard.field(fieldName).val().trim()) {
                    continue;
                }

                out.push(wizard._missingEntry(fieldName, target));
            }
        }

        if(wizardConfig.missingExtra) {
            var extraList = wizardConfig.missingExtra();

            for(var extraIdx = 0; extraIdx < extraList.length; extraIdx++) {
                var extra = extraList[extraIdx];
                out.push(wizard._missingEntry(extra.field, extra));
            }
        }

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // The open questions a save has to wait on. A create is one walk ending in one
    // save, so it waits on all of them - an edit is a page per step, each saved from
    // where it is, so it waits only on the step it is on and leaves the questions the
    // other steps ask to the saves made there.
    wizard._missingToWaitOn = function() {

        var missingList = wizard.missingList();

        if(!wizard.state.isEdit) {
            return missingList;
        }

        var out = [];

        for(var entryIdx = 0; entryIdx < missingList.length; entryIdx++) {
            if(missingList[entryIdx].step === wizard.state.currentStep) {
                out.push(missingList[entryIdx]);
            }
        }

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // Takes the marks of the last refused save off the rows - whatever they asked for
    // is answered by now or is about to be asked for again. The fields themselves are
    // not touched here, the shared validator taking its own mark off each one the
    // moment it is answered.
    wizard._clearMissing = function() {

        var wizardConfig = wizard.config;

        $('.' + wizardConfig.missingClass).removeClass(wizardConfig.missingClass);
        $('.' + wizardConfig.pulsateClass).removeClass(wizardConfig.pulsateClass);
    };

// ////////////////////////////////////////////////////////////////////////

    // Marks every question still open where it is asked - the label naming the row goes
    // red, the same red the field under it wears. Gives back the cells to pulse.
    wizard._markMissing = function(missingList) {

        var wizardConfig = wizard.config;
        var out = $();

        for(var entryIdx = 0; entryIdx < missingList.length; entryIdx++) {

            var entry = missingList[entryIdx];

            entry.cell.addClass(wizardConfig.missingClass);
            out = out.add(entry.cell);
        }

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // Whether every question the save has to wait on has been answered, and if not,
    // where the first one still open is asked. All of them pulse, wherever they are -
    // with the review on screen they are read there, every open question at once,
    // anywhere else the page goes to the step the first one is given on and marks the
    // rows asking for them.
    wizard.checkMissing = function() {

        var wizardConfig = wizard.config;
        var missingList = wizard._missingToWaitOn();

        wizard._clearMissing();

        if(!missingList.length) {
            return true;
        }

        // Wherever the questions are read, the rows asking them are marked, so a step
        // walked back to says on its own what it is still waiting for
        var cellList = wizard._markMissing(missingList);

        if(wizard.state.currentStep === wizardConfig.stepCount - 1) {

            wizard.review.render();

            var missingValueList = $('#' + idPrefix + '-review .' + kit.review.config.missingValueClass);

            wizard.pulsate(missingValueList);
            wizard.reveal(missingValueList[0]);

            return false;
        }

        // Every open question pulses where it is asked, on whichever step that is,
        // and the page goes to the first of them
        var first = missingList[0];

        wizard.goToStep(first.step);
        wizard.pulsate(cellList);
        wizard.reveal(first.cell[0]);

        return false;
    };

// ////////////////////////////////////////////////////////////////////////

    wizard.goToStep = function(stepIndex) {

        var wizardConfig = wizard.config;

        if(stepIndex < 0) {
            return;
        }
        if(stepIndex >= wizardConfig.stepCount) {
            return;
        }

        // Any open micro-form belongs to the step being left behind ..
        wizard.forms.close();

        wizard.state.currentStep = stepIndex;

        // .. show only the body of the current step ..
        for(var bodyIdx = 0; bodyIdx < wizardConfig.stepCount; bodyIdx++) {
            var body = $('#' + idPrefix + '-step-body-' + bodyIdx);
            body.prop('hidden', bodyIdx !== stepIndex);
        }

        // .. the step strip marks where the user is and what is already done ..
        $('#' + idPrefix + '-steps .wizard-step').each(function() {
            var step = $(this);
            var stepNumber = parseInt(step.attr('data-step'));
            var isCurrent = stepNumber === stepIndex;

            step.removeClass('wizard-step-active wizard-step-done dashboard-tab-active');
            step.attr('aria-selected', isCurrent ? 'true' : 'false');

            if(isCurrent) {
                step.addClass('wizard-step-active dashboard-tab-active');
            }
            else if(stepNumber < stepIndex) {
                step.addClass('wizard-step-done');
            }
        });

        // .. the review step renders itself from the form each time it opens ..
        var isLastStep = stepIndex === wizardConfig.stepCount - 1;
        if(isLastStep) {
            wizard.review.render();
        }

        // .. and the footer follows the position - there is nothing to go back to from
        // the first step. An edit has no walk in its footer for the position to follow.
        if(!wizard.state.isEdit) {
            $('#' + idPrefix + '-back').prop('disabled', stepIndex === 0);
            $('#' + idPrefix + '-next').text(isLastStep ? wizardConfig.finishLabel : wizardConfig.nextLabel);
        }
    };

// ////////////////////////////////////////////////////////////////////////

    // What the shared validator is pointed at, it asking every required field it finds
    // inside. A create is one walk ending in one save, so the whole form answers for it -
    // an edit is a page per step, each saved from where it is, so only the step on screen
    // is asked and a field of another step is left to the save made there.
    wizard._requiredScope = function() {

        if(wizard.state.isEdit) {
            return $('#' + idPrefix + '-step-body-' + wizard.state.currentStep);
        }

        return $(wizard.config.formSelector);
    };

// ////////////////////////////////////////////////////////////////////////

    // The button a save was asked for through - the one ending the walk on a create,
    // the Save an edit shows in its place. It is what the answer is shown beside.
    wizard._actionButton = function() {

        var buttonId = wizard.state.isEdit ? '-save' : '-next';
        var out = document.getElementById(idPrefix + buttonId);

        return out;
    };

// ////////////////////////////////////////////////////////////////////////

    // Whether a save is running - the spinner after the button that asked for it turns
    // and every footer button is disabled, so a second click cannot post the form twice.
    wizard._setSaving = function(isSaving) {

        var wizardConfig = wizard.config;
        var spinner = $('#' + idPrefix + ' .wizard-footer-center .' + wizardConfig.spinnerClass);

        spinner.toggleClass(wizardConfig.spinnerActiveClass, isSaving);

        $('#' + idPrefix + '-back, #' + idPrefix + '-next, #' + idPrefix + '-save').prop('disabled', isSaving);

        // Back has nothing behind it on the first step and stays disabled there
        if(!isSaving && wizard.state.currentStep === 0) {
            $('#' + idPrefix + '-back').prop('disabled', true);
        }
    };

// ////////////////////////////////////////////////////////////////////////

    // Where a save that went through leaves for - the list page the form closes to,
    // pointed at the saved row so that page highlights it.
    wizard._redirectAfterSave = function(savedId) {

        // A list URL that has a query string of its own takes the highlight as one more parameter ..
        var hasQueryString = wizard.state.listUrl.indexOf('?') !== -1;
        var separator = hasQueryString ? '&' : '?';

        // .. and one without a query string opens its query string with it.
        var url = wizard.state.listUrl + separator + wizard.config.highlightParam + '=' + encodeURIComponent(savedId);
        window.location.href = url;
    };

// ////////////////////////////////////////////////////////////////////////

    wizard.save = function() {

        var wizardConfig = wizard.config;
        var form = $(wizardConfig.formSelector);

        // The instance writes its hidden fields first, e.g. serialized rows -
        // and it may refuse the save outright, having said why itself ..
        if(wizardConfig.beforeSave) {
            if(wizardConfig.beforeSave(form) === false) {
                return;
            }
        }

        // .. the fields say for themselves what they are still waiting for, in the frame,
        // the honey and the message every form on the dashboard says it in ..
        var isFormValid = $.fn.zato.is_form_valid(wizard._requiredScope());

        // .. the wizard says the rest of it - the row asking each question, the review
        // reading them all and the step to go to - and both have to be satisfied ..
        var isAnswered = wizard.checkMissing();

        if(!isFormValid || !isAnswered) {
            return;
        }

        // .. then the synchronous uniqueness checks ..
        if(!$.fn.zato.validate_unique_on_submit(form)) {
            return;
        }

        // .. what was typed is taken without the spaces around it, a name being the same
        // name however it was pasted in ..
        form.find('input[type="text"], textarea').each(function() {
            $(this).val($(this).val().trim());
        });

        // .. while the save runs, the spinner after the button that asked for it turns ..
        var startedAt = Date.now();
        wizard._setSaving(true);

        // .. a save that went through leaves for the list page with the saved row
        // highlighted, once the spinner has been on screen for its minimum, and one
        // that did not says so beside the button in the very tooltip an inline edit
        // answers with, keeping the whole of what came back one click away.
        var inlineConfig = $.fn.zato.inline_edit.config;

        $.fn.zato.action_runner.run({
            link_elem: wizard._actionButton(),
            url: form.attr('action'),
            data: form.serialize(),
            placement: inlineConfig.confirmation_placement,
            spinner_label: inlineConfig.saving_label,
            details_modal_title: inlineConfig.details_modal_title,
            show_spinner: false,

            // The endpoint answers with JSON carrying the saved object's id when it saved
            // and with the exception when it did not
            parse: function(jqXHR) {

                var isHttpOk = (jqXHR.status >= 200 && jqXHR.status < 300);
                var savedId = '';

                if(isHttpOk) {
                    savedId = JSON.parse(jqXHR.responseText).id;
                }

                return {
                    is_success: isHttpOk,
                    saved_id: savedId,
                    label: isHttpOk ? inlineConfig.saved_label : inlineConfig.error_label,
                    details_title: inlineConfig.error_label,
                    details_body: jqXHR.responseText,
                    details_lexer: '',
                    status_code: jqXHR.status
                };
            },

            on_success: function(instance, result) {

                // The spinner stays until its minimum has passed, so a fast save does not flash it
                var elapsed = Date.now() - startedAt;
                var remaining = Math.max(0, wizardConfig.saveSpinnerMinMs - elapsed);

                setTimeout(function() {
                    wizard._redirectAfterSave(result.saved_id);
                }, remaining);
            },

            on_error: function() {
                wizard._setSaving(false);
            }
        });
    };

// ////////////////////////////////////////////////////////////////////////

};

// ////////////////////////////////////////////////////////////////////////

})(jQuery);
