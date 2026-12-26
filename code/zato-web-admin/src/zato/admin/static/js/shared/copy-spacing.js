/*
 * Spacing of copied text.
 *
 * A browser copies the text of neighboring elements without any whitespace
 * when only the stylesheet separates them, e.g. the children of a flex box.
 * A copy handler of the document compares the copied text with the places
 * of its text nodes and adds the missing whitespace - a new line between
 * boxes that are one above another, a space between those side by side.
 *
 * The text of fields and editors is copied as it is.
 */

(function() {

var copySpacing = {};
$.fn.zato.copy_spacing = copySpacing;

copySpacing.config = {

    // The distance between two inline elements, in pixels, that is a visible space
    shortestGap: 2,

    // Elements that copy their own text
    fieldSelector: 'input, textarea, [contenteditable="true"], .ace_editor'
};

// ////////////////////////////////////////////////////////////////////////

// The selected parts of the text nodes of a range that are displayed, in the order of the document
copySpacing.partsOf = function(range) {
    var out = [];
    var root = range.commonAncestorContainer;
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    var node = root.nodeType === Node.TEXT_NODE ? root : walker.nextNode();

    while (node !== null) {
        if (range.intersectsNode(node)) {
            var start = node === range.startContainer ? range.startOffset : 0;
            var end = node === range.endContainer ? range.endOffset : node.length;
            var text = node.data.slice(start, end);

            if (text.trim() !== '') {
                var place = document.createRange();
                place.setStart(node, start);
                place.setEnd(node, end);

                var boxes = place.getClientRects();
                if (boxes.length !== 0) {
                    out.push({
                        node: node,
                        text: text.replace(/\s+/g, ''),
                        first: boxes[0],
                        last: boxes[boxes.length - 1],
                        isSelectable: getComputedStyle(node.parentElement).userSelect !== 'none'
                    });
                }
            }
        }
        node = walker.nextNode();
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Whether an element that contains one of two neighboring texts is a box of its own
copySpacing.isBox = function(node, ancestor) {
    var child = node;

    while (child.parentNode !== ancestor) {
        child = child.parentNode;
    }
    if (child.nodeType === Node.TEXT_NODE) {
        return false;
    }

    var display = getComputedStyle(child).display;
    return !display.startsWith('inline') && display !== 'contents';
};

// ////////////////////////////////////////////////////////////////////////

// The whitespace that is visible between two texts, empty if there is none
copySpacing.separatorOf = function(before, after) {
    var range = document.createRange();
    range.setStart(before.node, 0);
    range.setEnd(after.node, 0);

    var ancestor = range.commonAncestorContainer;
    var isApart = copySpacing.isBox(before.node, ancestor) || copySpacing.isBox(after.node, ancestor);
    var isOtherLine = after.first.top >= before.last.bottom - 1 || before.last.top >= after.first.bottom - 1;
    var gap = Math.max(after.first.left - before.last.right, before.last.left - after.first.right);
    var out = '';

    if (isApart) {
        out = isOtherLine ? '\n' : ' ';
    } else if (!isOtherLine && gap >= copySpacing.config.shortestGap) {
        out = ' ';
    }

    return out;
};

// ////////////////////////////////////////////////////////////////////////

// Adds the missing whitespace to a copied text. Returns null if the text does not match the parts.
copySpacing.addSpaces = function(copied, parts) {
    var out = '';
    var position = 0;
    var previous = null;

    function isSpace(index) {
        return index < copied.length && /\s/.test(copied[index]);
    }

    // The position after a text whose whitespace is ignored, -1 if the copied text does not continue with it
    function endOf(text) {
        var index = position;

        for (var textIndex = 0; textIndex < text.length; textIndex++) {
            while (isSpace(index)) {
                index += 1;
            }
            if (index >= copied.length || copied[index].toLowerCase() !== text[textIndex].toLowerCase()) {
                return -1;
            }
            index += 1;
        }

        return index;
    }

    for (var partIndex = 0; partIndex < parts.length; partIndex++) {
        var part = parts[partIndex];
        var end = endOf(part.text);

        // Some browsers omit the text that cannot be selected and some do not
        if (!part.isSelectable) {
            if (end !== -1) {
                position = end;
            }
            continue;
        }
        if (end === -1) {
            return null;
        }

        if (previous !== null && !isSpace(position) && !/\s$/.test(out)) {
            out += copySpacing.separatorOf(previous, part);
        }
        out += copied.slice(position, end);
        position = end;
        previous = part;
    }

    return out + copied.slice(position);
};

// ////////////////////////////////////////////////////////////////////////

copySpacing.onCopy = function(event) {
    var selection = window.getSelection();
    var element = event.target.nodeType === Node.TEXT_NODE ? event.target.parentElement : event.target;
    var isField = element instanceof Element && element.closest(copySpacing.config.fieldSelector) !== null;

    if (event.defaultPrevented || isField || selection.isCollapsed || selection.rangeCount !== 1) {
        return;
    }

    var range = selection.getRangeAt(0);
    var copied = selection.toString();
    var text = copySpacing.addSpaces(copied, copySpacing.partsOf(range));

    // A text with nothing to add is copied by the browser
    if (text === null || text === copied) {
        return;
    }

    var content = document.createElement('div');
    content.appendChild(range.cloneContents());

    event.clipboardData.setData('text/plain', text);
    event.clipboardData.setData('text/html', content.innerHTML);
    event.preventDefault();
};

// ////////////////////////////////////////////////////////////////////////

document.addEventListener('copy', copySpacing.onCopy);

})();
