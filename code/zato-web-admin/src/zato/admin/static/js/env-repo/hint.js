// The hint by the Connect button, with the link to a new repository from the template, there as long as the field is empty.
$.fn.zato.envRepo.initHint = function() {

    const config = $.fn.zato.envRepo.config;
    const button = $('#action-button');

    const link = $('<a></a>').attr('href', button.data('new-repo-url')).attr('target', '_blank').attr('rel', 'noopener')
        .text(button.data('new-repo-label'));

    // Once the link was clicked, a repository is on its way and the hint is not shown again.
    link.on('click', function() {
        window.sessionStorage.setItem(config.creatingKey, '1');
        $.fn.zato.envRepo.updateHint();
    });

    const content = $('<span class="env-repo-hint"></span>').text(button.data('new-repo-hint')).append($('<br>')).append(link);

    $.fn.zato.envRepo.state.hint = tippy(button[0], {
        content: content[0],
        placement: config.hintPlacement,
        theme: config.hintTheme,
        arrow: true,
        interactive: true,
        trigger: 'manual',
        hideOnClick: false,
        duration: [200, 0],
        appendTo: document.body,
    });
};

// ////////////////////////////////////////////////////////////////////////

// Returns whether a repository is being created on GitHub right now, and forgets it if asked to.
$.fn.zato.envRepo.isCreating = function(shouldForget) {

    const config = $.fn.zato.envRepo.config;
    const out = window.sessionStorage.getItem(config.creatingKey) === '1';

    if(shouldForget) {
        window.sessionStorage.removeItem(config.creatingKey);
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

$.fn.zato.envRepo.updateHint = function() {

    const hint = $.fn.zato.envRepo.state.hint;

    if(!hint) {
        return;
    }

    // The hint is for someone with no repository, and once the link in it was clicked there is one on the way.
    if($('#repo-url').val().trim() || $.fn.zato.envRepo.isCreating(false)) {
        hint.hide();
    }
    else {
        hint.show();
    }
};
