
// /////////////////////////////////////////////////////////////////////////////

// Message flow replay - the bar under the canvas and the keys. Play with the
// speed beside it, the three clocks, the track the playhead walks with one
// tick per event, the clock face and a failure's freeze note. Every control
// wears an icon and says its own name natively.

// /////////////////////////////////////////////////////////////////////////////

(function($) {

var kit = $.fn.zato.dashboard_kit;
var replay = $.fn.zato.message_flow.replay;

// /////////////////////////////////////////////////////////////////////////////

// The strokes every icon on the bar is drawn from
replay.icons = {

    play: [
        {d: 'M8 5v14l11-7z', isFilled: true}
    ],

    pause: [
        {d: 'M6 5h4v14H6z', isFilled: true},
        {d: 'M14 5h4v14h-4z', isFilled: true}
    ],

    // Actual time is a clock face - the events standing where the time really put them
    clock: [
        {d: 'M12 3a9 9 0 1 1-0.01 0'},
        {d: 'M12 7v5l3.5 2'}
    ]
};

// /////////////////////////////////////////////////////////////////////////////

replay.newIcon = function(name, className) {
    var svgNamespace = 'http://www.w3.org/2000/svg';

    var icon = document.createElementNS(svgNamespace, 'svg');
    icon.setAttribute('viewBox', '0 0 24 24');
    icon.setAttribute('width', '13');
    icon.setAttribute('height', '13');
    icon.setAttribute('class', className);

    var parts = replay.icons[name];

    for (var partIndex = 0; partIndex < parts.length; partIndex++) {
        var part = parts[partIndex];

        var path = document.createElementNS(svgNamespace, 'path');
        path.setAttribute('d', part.d);

        if (part.isFilled) {
            path.setAttribute('fill', 'currentColor');
            path.setAttribute('stroke', 'none');
        }
        else {
            path.setAttribute('fill', 'none');
            path.setAttribute('stroke', 'currentColor');
            path.setAttribute('stroke-width', '2');
            path.setAttribute('stroke-linecap', 'round');
            path.setAttribute('stroke-linejoin', 'round');
        }

        icon.appendChild(path);
    }

    return icon;
};

// /////////////////////////////////////////////////////////////////////////////

replay.updateBar = function() {
    var state = replay.state;
    var bar = replay.bar();

    var playheadPercent = (state.position / state.totalScaled * 100) + '%';

    var playhead = bar.querySelector('.message-flow-replay-playhead');
    playhead.style.left = playheadPercent;

    // The walked band ends where the playhead stands, and there is none while
    // the drawing stands still
    var played = bar.querySelector('.message-flow-replay-played');
    played.style.width = state.isActive ? playheadPercent : '0';

    // The one control that changes its face - the triangle while the clock
    // stands, the bars while it runs
    var playButton = bar.querySelector('.message-flow-replay-play');

    playButton.classList.toggle('message-flow-replay-playing', state.isPlaying);
    playButton.title = state.isPlaying ? replay.config.pauseLabel : replay.config.playLabel;

    // The clock face - the wall time the playhead stands at and how far past
    // the first event that is
    var realMs = replay.positionToRealMs(state.position);
    var wallMs = state.startMs + realMs;

    var wallText = kit.format_local_time_precise(new Date(wallMs).toISOString()).slice(11);

    bar.querySelector('.message-flow-replay-wall').textContent = wallText;
    bar.querySelector('.message-flow-replay-elapsed').textContent = '+' + kit.format_duration_ms(Math.round(realMs));
};

// /////////////////////////////////////////////////////////////////////////////

replay.setNote = function(text) {
    var note = replay.bar().querySelector('.message-flow-replay-note');

    note.textContent = text;
    note.classList.toggle('message-flow-replay-note-bad', text !== '');
};

// /////////////////////////////////////////////////////////////////////////////

// The bar's own parts, built once - only the ticks are each journey's own
replay.buildBar = function() {
    var config = replay.config;
    var bar = replay.bar();

    var playButton = document.createElement('button');
    playButton.type = 'button';
    playButton.className = 'message-flow-replay-button message-flow-replay-play';
    playButton.title = config.playLabel;
    playButton.appendChild(replay.newIcon('play', 'message-flow-replay-icon-play'));
    playButton.appendChild(replay.newIcon('pause', 'message-flow-replay-icon-pause'));
    bar.appendChild(playButton);

    playButton.addEventListener('click', function(event) {
        replay.togglePlay();

        // The button lets the focus go, so the space bar stays the clock's
        event.currentTarget.blur();
    });

    // How fast the clock runs, worn the way a volume slider is
    var speed = document.createElement('input');
    speed.type = 'range';
    speed.className = 'message-flow-replay-speed';
    speed.min = String(config.speedLeast);
    speed.max = String(config.speedMost);
    speed.step = String(config.speedStep);
    speed.value = String(config.speedPlain);
    speed.title = config.speedLabel + ' ' + (config.speedPlain / 100) + config.speedUnit;
    bar.appendChild(speed);

    speed.addEventListener('input', function(event) {
        var hundredths = parseInt(event.currentTarget.value, 10);

        replay.state.speed = hundredths / 100;
        event.currentTarget.title = config.speedLabel + ' ' + (hundredths / 100) + config.speedUnit;
    });

    // The slider lets the focus go once set, so the keys stay the pass's own
    speed.addEventListener('change', function(event) {
        event.currentTarget.blur();
    });

    // Whether the track spaces the events by the real time between them - a
    // toggle, lit while on, standing off until asked
    var actualButton = document.createElement('button');
    actualButton.type = 'button';
    actualButton.className = 'message-flow-replay-button message-flow-replay-actual';
    actualButton.title = config.actualTimeLabel;
    actualButton.appendChild(replay.newIcon('clock', 'message-flow-replay-icon'));
    bar.appendChild(actualButton);

    actualButton.addEventListener('click', function(event) {
        replay.setActualTime(!replay.state.isActualTime);
        event.currentTarget.blur();
    });

    var track = document.createElement('div');
    track.className = 'message-flow-replay-track';
    bar.appendChild(track);

    // The band of the track already walked - it grows with the playhead, under
    // the ticks
    var played = document.createElement('div');
    played.className = 'message-flow-replay-played';
    track.appendChild(played);

    var ticks = document.createElement('div');
    ticks.className = 'message-flow-replay-ticks';
    track.appendChild(ticks);

    var playhead = document.createElement('div');
    playhead.className = 'message-flow-replay-playhead';
    track.appendChild(playhead);

    // The track is a debugger - a press puts the playhead there and a pull
    // walks it both ways, the drawing following live
    var isScrubbing = false;

    var seekToPointer = function(event) {
        var rect = track.getBoundingClientRect();
        var share = (event.clientX - rect.left) / rect.width;

        if (share < 0) {
            share = 0;
        }

        if (share > 1) {
            share = 1;
        }

        replay.seek(share * replay.state.totalScaled);
    };

    track.addEventListener('mousedown', function(event) {
        if (event.button !== 0) {
            return;
        }

        isScrubbing = true;
        seekToPointer(event);

        // The pull must not start selecting the page's text
        event.preventDefault();
    });

    window.addEventListener('mousemove', function(event) {
        if (isScrubbing) {
            seekToPointer(event);
        }
    });

    window.addEventListener('mouseup', function() {
        isScrubbing = false;
    });

    var clock = document.createElement('div');
    clock.className = 'message-flow-replay-clock';
    bar.appendChild(clock);

    var wall = document.createElement('span');
    wall.className = 'message-flow-replay-wall';
    clock.appendChild(wall);

    var elapsed = document.createElement('span');
    elapsed.className = 'message-flow-replay-elapsed';
    clock.appendChild(elapsed);

    var note = document.createElement('span');
    note.className = 'message-flow-replay-note';
    bar.appendChild(note);
};

// /////////////////////////////////////////////////////////////////////////////

// One tick per event, standing where the event stands on the scaled axis,
// a failure's tick in the failure's own ink
replay.buildTicks = function() {
    var state = replay.state;
    var ticks = replay.bar().querySelector('.message-flow-replay-ticks');

    ticks.textContent = '';

    for (var eventIndex = 0; eventIndex < state.events.length; eventIndex++) {
        var event = state.events[eventIndex];

        var tick = document.createElement('span');
        tick.className = 'message-flow-replay-tick';

        if (replay.isBadOutcome(event.model)) {
            tick.className += ' message-flow-replay-tick-bad';
        }

        tick.style.left = (event.scaled / state.totalScaled * 100) + '%';
        ticks.appendChild(tick);
    }
};

// /////////////////////////////////////////////////////////////////////////////

// Every tick the pass has walked past wears the page's selection amber, the
// way the node and the row the pass stands on do - none when nothing has
// played yet
replay.markPlayedTicks = function(playedCount) {
    var ticks = replay.bar().querySelectorAll('.message-flow-replay-tick');

    for (var tickIndex = 0; tickIndex < ticks.length; tickIndex++) {
        ticks[tickIndex].classList.toggle('message-flow-replay-tick-played', tickIndex < playedCount);
    }
};

// /////////////////////////////////////////////////////////////////////////////

// The keyboard - the keys are live whenever a journey is on the bar, and the
// first of them starts the pass the way the buttons do
replay.onKeyDown = function(event) {
    if (replay.state.events.length === 0) {
        return;
    }

    // Whatever is being typed elsewhere is not for the clock - only the
    // bar's own slider is no such place, its keys stay the pass's own
    if (event.target.matches('input, textarea') && !event.target.matches('.message-flow-replay-speed')) {
        return;
    }

    // With a node picked by hand and the clock standing, the keys walk the
    // drawing instead - only the space bar still starts the clock
    if ($.fn.zato.message_flow.keyboard.isWalking(event) && event.key !== ' ') {
        return;
    }

    if (event.key === ' ') {
        replay.togglePlay();
    }
    else if (event.key === 'ArrowRight') {
        replay.stepForward();
    }
    else if (event.key === 'ArrowLeft') {
        replay.stepBack();
    }
    else if (event.key === 'Home') {

        // Home is the first node standing lit with its exchange open, not
        // the dark room before it
        replay.seek(replay.state.events[0].scaled);
    }
    else if (event.key === 'End') {
        replay.seek(replay.state.totalScaled);
    }
    else if (event.key === 't' || event.key === 'T') {
        replay.setActualTime(!replay.state.isActualTime);
    }
    else if (event.key === 'Escape') {

        // Without a pass Esc stays the page's own - it clears the selection
        if (replay.state.isActive) {
            replay.disarm();
        }
        else {
            return;
        }
    }
    else {
        return;
    }

    event.preventDefault();
};

// /////////////////////////////////////////////////////////////////////////////

})(jQuery);
