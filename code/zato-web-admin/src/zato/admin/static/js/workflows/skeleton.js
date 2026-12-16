'use strict';

// The skeleton that stands in place of the screen of the workflows while the next screen is read from the server -
// the screen of an item of the navigation, of a link or a row of the screen shown, or of a search of the screen shown.
// An item of the navigation is marked at once, and the screen shown is kept in place until the next screen is read,
// or until it has been read for longer than the configured time, when the skeleton is put in its place, so that
// a screen read at once replaces the screen shown with nothing drawn in between. The address of the screen read
// is added to the history of the browser, and moving back or forward in the history reads its screen the same way.
// A form that posts an action is sent by the browser as a page of its own.

(function() {

// ////////////////////////////////////////////////////////////////////////

var skeleton = {};

skeleton.config = {
    holderId: 'workflows-integrations',
    itemSelector: '.workflows-navigation-item',
    activeItemClass: 'workflows-navigation-item-active',
    screenId: 'workflows-screen',
    templateId: 'workflows-skeleton',

    // The addresses whose screens are read in place of the screen shown
    basePath: '/zato/workflows/',

    // A row that opens an address, the elements of a row that a click on them leaves to themselves,
    // and the links that act in the page instead of opening their address
    rowSelector: '[data-href]',
    rowAddressAttribute: 'data-href',
    rowExemptSelector: 'a, button, input, label, select, textarea, [data-copy]',
    linkExemptSelector: '[data-form], [data-copy], [data-confirm]',

    // The method of a form whose screen is read in place of the screen shown
    readMethod: 'get',

    // The attributes of an item naming its screen, and of a screen read naming the item it belongs to and its title
    routeAttribute: 'data-route',
    activeAttribute: 'data-active',
    titleAttribute: 'data-title',

    // What follows the title of a screen in the title of the page
    titleSuffix: ' - Zato',

    // The header naming the element a screen read is put in place of
    fragmentHeader: 'X-App-Fragment',

    // The events of a screen about to be replaced and of a screen put in its place
    leaveEvent: 'workflows:leave',
    screenEvent: 'workflows:screen',

    // How long a screen is read, in milliseconds, before the skeleton is put in place of the screen shown
    showAfter: 400,

    // The error a read given up for a later one fails with
    abortError: 'AbortError'
};

// The read of a screen under way, which a later read gives up
skeleton.screenRead = null;

// The timer that puts the skeleton in place if the screen is still being read when it fires
skeleton.timer = null;

// Whether the screen shown was told that it is about to be replaced
skeleton.hasLeft = false;

// ////////////////////////////////////////////////////////////////////////

// Starts the timer of a screen read, in place of the timer of an earlier read.
skeleton.wait = function(onSlow) {

    skeleton.stopWaiting();

    skeleton.timer = window.setTimeout(function() {
        skeleton.timer = null;
        onSlow();
    }, skeleton.config.showAfter);
};

// ////////////////////////////////////////////////////////////////////////

skeleton.stopWaiting = function() {

    if (skeleton.timer !== null) {
        window.clearTimeout(skeleton.timer);
        skeleton.timer = null;
    }
};

// ////////////////////////////////////////////////////////////////////////

// Marks the item of the navigation of the given route as the active one.
skeleton.markItem = function(route) {

    var config = skeleton.config;
    var items = document.querySelectorAll(config.itemSelector);

    for (var index = 0; index < items.length; index++) {
        items[index].classList.toggle(config.activeItemClass, items[index].getAttribute(config.routeAttribute) === route);
    }
};

// ////////////////////////////////////////////////////////////////////////

// Tells the screen shown, once per read, that it is about to be replaced.
skeleton.leave = function() {

    if (!skeleton.hasLeft) {
        skeleton.hasLeft = true;
        document.dispatchEvent(new CustomEvent(skeleton.config.leaveEvent));
    }
};

// ////////////////////////////////////////////////////////////////////////

// Puts the skeleton in place of the screen shown.
skeleton.show = function() {

    var config = skeleton.config;
    var template = document.getElementById(config.templateId);
    var shown = template.content.firstElementChild.cloneNode(true);

    skeleton.leave();
    document.getElementById(config.screenId).replaceWith(shown);
};

// ////////////////////////////////////////////////////////////////////////

// Puts a screen read in place of the screen shown or of its skeleton, with its title and its item of the navigation,
// and the scripts of the page attach to it as to the screen the page opened with.
skeleton.put = function(html) {

    var config = skeleton.config;

    skeleton.leave();
    document.getElementById(config.screenId).outerHTML = html;

    var screen = document.getElementById(config.screenId);
    document.title = screen.getAttribute(config.titleAttribute) + config.titleSuffix;
    skeleton.markItem(screen.getAttribute(config.activeAttribute));

    document.dispatchEvent(new CustomEvent(config.screenEvent));
};

// ////////////////////////////////////////////////////////////////////////

// Reads the screen at the address in place of the screen shown, giving up the read still under way. A screen read
// from an item of the navigation adds its address to the history, and a screen that could not be read is opened
// as a page of its own, which shows the failure as the server answered it.
skeleton.read = function(address, isAddedToHistory) {

    var config = skeleton.config;

    if (skeleton.screenRead !== null) {
        skeleton.screenRead.abort();
    }

    skeleton.screenRead = new AbortController();
    skeleton.hasLeft = false;
    skeleton.wait(skeleton.show);

    var headers = {};
    headers[config.fragmentHeader] = config.screenId;

    var request = window.fetch(address, {credentials: 'same-origin', headers: headers, signal: skeleton.screenRead.signal});

    var answered = request.then(function(response) {
        return response.text().then(function(text) {
            return {response: response, text: text};
        });
    });

    var out = answered.then(function(answer) {

        skeleton.stopWaiting();
        skeleton.screenRead = null;

        if (!answer.response.ok) {
            window.location.assign(address);
            return;
        }

        if (isAddedToHistory) {
            window.history.pushState(null, '', answer.response.url);
        }

        skeleton.put(answer.text);

    }, function(error) {

        if (error.name === config.abortError) {
            return;
        }

        skeleton.stopWaiting();
        window.location.assign(address);
    });

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Whether an address is that of a screen of the workflows, other than a place in the screen shown.
skeleton.isScreenAddress = function(url) {

    var isOwn = url.origin === window.location.origin && url.pathname.indexOf(skeleton.config.basePath) === 0;
    var isPlace = url.hash !== '' && url.pathname === window.location.pathname && url.search === window.location.search;

    var out = isOwn && !isPlace;
    return out;
};

// ////////////////////////////////////////////////////////////////////////

// A click on a link or on a row of a screen reads its screen, an item of the navigation marked at once, while a click
// that opens the address elsewhere, with a modifier key or with a button other than the main one, is left
// to the browser, as is a link that acts in the page.
skeleton.onClick = function(event) {

    var config = skeleton.config;

    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
        return;
    }

    var link = event.target.closest('a[href]');

    if (link !== null) {

        if (link.target !== '' || link.hasAttribute('download') || link.matches(config.linkExemptSelector)) {
            return;
        }

        var url = new URL(link.href);

        if (!skeleton.isScreenAddress(url)) {
            return;
        }

        event.preventDefault();

        if (link.matches(config.itemSelector)) {
            skeleton.markItem(link.getAttribute(config.routeAttribute));
        }

        skeleton.read(url.href, true);
        return;
    }

    var row = event.target.closest(config.rowSelector);

    if (row === null || event.target.closest(config.rowExemptSelector) !== null) {
        return;
    }

    // A click that ends the selection of a text in the row leaves the text selected, to be copied
    if (!window.getSelection().isCollapsed) {
        return;
    }

    skeleton.read(new URL(row.getAttribute(config.rowAddressAttribute), window.location.href).href, true);
};

// ////////////////////////////////////////////////////////////////////////

// A search of a screen reads the screen of its address and of its fields, while a form that posts an action
// is left to the browser.
skeleton.onSubmit = function(event) {

    var form = event.target;

    if (form.method !== skeleton.config.readMethod) {
        return;
    }

    var url = new URL(form.action);

    if (!skeleton.isScreenAddress(url)) {
        return;
    }

    event.preventDefault();

    url.search = new URLSearchParams(new FormData(form, event.submitter)).toString();
    skeleton.read(url.href, true);
};

// ////////////////////////////////////////////////////////////////////////

skeleton.onHistory = function() {
    skeleton.read(window.location.href, false);
};

// ////////////////////////////////////////////////////////////////////////

skeleton.init = function() {

    var holder = document.getElementById(skeleton.config.holderId);

    holder.addEventListener('click', skeleton.onClick);
    holder.addEventListener('submit', skeleton.onSubmit);
    window.addEventListener('popstate', skeleton.onHistory);
};

// ////////////////////////////////////////////////////////////////////////

window.workflowsSkeleton = skeleton;

document.addEventListener('DOMContentLoaded', skeleton.init);

// ////////////////////////////////////////////////////////////////////////

})();
