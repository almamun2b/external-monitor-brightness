/* External Monitor Brightness - GNOME Shell 42 extension
 * Adds one brightness slider per external monitor to the system menu and/or
 * a top-bar icon with its own menu; which ones are shown follows the
 * show-system-menu / show-panel-icon settings (set from the GUI, the
 * extension preferences or dconf Editor) and updates live.
 * All work is delegated to the bundled brightness.py CLI.
 *
 * Monitors are discovered with `brightness.py list` every time a menu opens,
 * so plugging a monitor in or out is picked up without restarting GNOME Shell.
 * Every monitor has its own state and talks to the CLI with `--display <key>`.
 *
 * Writes are serialized per monitor: at most one `set` runs at a time and,
 * while it runs, only the newest requested value is kept. Reads never
 * overwrite a value the user has just chosen.
 */

const { Clutter, GLib, Gio, GObject, St } = imports.gi;
const Main = imports.ui.main;
const MessageTray = imports.ui.messageTray;
const PanelMenu = imports.ui.panelMenu;
const PopupMenu = imports.ui.popupMenu;
const Slider = imports.ui.slider;
const ExtensionUtils = imports.misc.extensionUtils;

const Me = ExtensionUtils.getCurrentExtension();
const CLI = GLib.build_filenamev([Me.path, 'brightness.py']);
const STATUS_ROLE = 'externalBrightness';
const DEBOUNCE_MS = 180;
const RETRY_MS = 2000;
const RETRY_MAX_MS = 30000;
const QUIET_FAILURES = 3;
const SPACER_HEIGHT = 10;
// Centre the top-bar menu under its icon.
const MENU_ALIGNMENT = 0.5;
// Gap between the "External monitor: …" label and its slider.
const LABEL_SLIDER_GAP = 8;
// Horizontal padding of the top-bar button (the theme default is 12px).
const PANEL_HPADDING = 6;
// Title used while there is a single monitor (or none detected yet).
const DEFAULT_TITLE = 'External monitor';
// Index of our first row in the system menu: GNOME's own brightness slider is
// item 0, our spacer is item 1.
const QUICK_FIRST_ROW = 2;

// GNOME's stock slider uses a 10% arrow-key step. This extension uses 1%.
const StepSlider = GObject.registerClass(
    class StepSlider extends Slider.Slider {
        vfunc_key_press_event(event) {
            const key = event.keyval;
            if (key === Clutter.KEY_Left || key === Clutter.KEY_Right) {
                const delta = key === Clutter.KEY_Right ? 0.01 : -0.01;
                this.value = Math.max(0, Math.min(this.value + delta, this._maxValue));
                return Clutter.EVENT_STOP;
            }
            return super.vfunc_key_press_event(event);
        }
    }
);

let enabled = false;
let updating = false;
let retryId = null;
let retryDelay = RETRY_MS;
let discoverInFlight = false;
let discoveryFailures = 0;
let cancellables = new Set();

// One entry per detected monitor, keyed by display key, in detection order.
// When nothing is detected (yet) it holds a single placeholder with key null,
// so the menus always show one row with a status text. Null while disabled.
let monitors = null;

let quickMenu = null;
let quickSpacer = null;
let panelButton = null;
let panelSpacer = null;
let menuSignals = [];
let settings = null;
let settingsSignals = [];
let noticeSource = null;
let noticeSignalId = null;

function clampPercent(value) {
    return Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
}

function makeMonitor(key, label) {
    return {
        key,
        label,
        text: 'Syncing…',
        lastPercent: null,
        lastMode: null,
        pendingPercent: null,
        setInFlight: false,
        getInFlight: false,
        // Bumped on every user change; older reads are stale.
        generation: 0,
        debounceId: null,
        failures: 0,
        dead: false,
        quick: null,
        panel: null,
    };
}

function monitorId(key) {
    return key || '';
}

function runCli(argumentsList, callback) {
    if (!enabled)
        return;

    const argv = ['python3', CLI, '--json'].concat(argumentsList);
    const cancellable = new Gio.Cancellable();
    let process;
    try {
        process = new Gio.Subprocess({
            argv,
            flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE,
        });
        process.init(null);
    } catch (error) {
        logError(error, 'External Monitor Brightness: cannot start CLI');
        callback(null, String(error));
        return;
    }

    cancellables.add(cancellable);
    process.communicate_utf8_async(null, cancellable, (source, result) => {
        cancellables.delete(cancellable);
        let stdout, stderr;
        try {
            [, stdout, stderr] = source.communicate_utf8_finish(result);
        } catch (error) {
            if (!(error instanceof GLib.Error && error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED)))
                logError(error, 'External Monitor Brightness: CLI error');
            if (enabled)
                callback(null, String(error));
            return;
        }
        if (!enabled)
            return;
        if (!source.get_successful()) {
            callback(null, (stderr || 'CLI failed').trim());
            return;
        }
        let state;
        try {
            state = JSON.parse(stdout.trim());
        } catch (error) {
            logError(error, 'External Monitor Brightness: CLI error');
            callback(null, String(error));
            return;
        }
        callback(state, null);
    });
}

// CLI arguments that target one monitor; --display is a global option and
// must come before the subcommand.
function monitorArguments(monitor, ...command) {
    return ['--display', monitor.key].concat(command);
}

// -- labels and slider values ---------------------------------------------

function rowsOf(monitor) {
    return [monitor.quick, monitor.panel].filter(row => row);
}

function titleFor(monitor) {
    return monitors.size > 1 ? monitor.label : DEFAULT_TITLE;
}

function setText(monitor, text) {
    monitor.text = text;
    const title = titleFor(monitor);
    for (const row of rowsOf(monitor)) {
        row.label.text = `${title}: ${text}`;
        row.slider.accessible_name = title;
    }
}

function showPercent(monitor) {
    const percent = monitor.lastPercent;
    setText(monitor, monitor.lastMode ? `${percent}% · ${monitor.lastMode}` : `${percent}%`);
}

// Move a monitor's sliders without emitting notify::value back into setValue().
function assignSliders(monitor, actual) {
    const sliderValue = actual / 100;
    updating = true;
    for (const row of rowsOf(monitor)) {
        if (Math.abs(row.slider.value - sliderValue) < 0.0001)
            continue;
        row.slider.block_signal_handler(row.signalId);
        row.slider.value = sliderValue;
        row.slider.unblock_signal_handler(row.signalId);
    }
    updating = false;
}

function renderMonitor(monitor) {
    for (const row of rowsOf(monitor))
        row.slider.reactive = Boolean(monitor.key);
    if (monitor.lastPercent !== null) {
        assignSliders(monitor, monitor.lastPercent);
        showPercent(monitor);
    } else {
        setText(monitor, monitor.text);
    }
}

function renderAll() {
    for (const monitor of monitors.values())
        renderMonitor(monitor);
}

// -- request state --------------------------------------------------------

function userBusy(monitor) {
    return monitor.setInFlight || monitor.pendingPercent !== null || monitor.debounceId !== null;
}

function anyMenuOpen() {
    return menuSignals.some(([menu]) => menu.isOpen);
}

function anyFailing() {
    if (discoveryFailures > 0)
        return true;
    for (const monitor of monitors.values()) {
        if (monitor.failures > 0)
            return true;
    }
    return false;
}

function clearRetry() {
    if (retryId !== null) {
        GLib.source_remove(retryId);
        retryId = null;
    }
}

// Retry with exponential backoff, and only while one of our menus is open;
// opening a menu always refreshes, so nothing polls in the background.
function scheduleRetry() {
    if (retryId !== null) {
        GLib.source_remove(retryId);
        retryId = null;
    }
    if (!enabled || !anyMenuOpen())
        return;
    retryId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, retryDelay, () => {
        retryId = null;
        if (enabled)
            refreshAll();
        return GLib.SOURCE_REMOVE;
    });
    retryDelay = Math.min(retryDelay * 2, RETRY_MAX_MS);
}

function applyState(monitor, state, error) {
    if (!enabled || monitor.dead)
        return;
    if (error || !state) {
        if (error)
            log(`External Monitor Brightness: CLI error: ${error}`);
        monitor.failures += 1;
        setText(monitor, monitor.failures > QUIET_FAILURES ? 'Not responding' : 'Syncing…');
        scheduleRetry();
        return;
    }
    monitor.failures = 0;
    if (!anyFailing()) {
        clearRetry();
        retryDelay = RETRY_MS;
    }

    const actual = clampPercent(state.value);
    monitor.lastPercent = actual;
    monitor.lastMode = state.mode_label || (state.mode === 'ddc' ? 'Hardware DDC/CI' : 'Software gamma');
    assignSliders(monitor, actual);
    showPercent(monitor);
}

function refresh(monitor) {
    if (!monitor.key || monitor.getInFlight || userBusy(monitor))
        return;
    const generation = monitor.generation;
    monitor.getInFlight = true;
    runCli(monitorArguments(monitor, 'get'), (state, error) => {
        monitor.getInFlight = false;
        // Drop reads that started before the user picked a new value.
        if (generation !== monitor.generation || userBusy(monitor))
            return;
        applyState(monitor, state, error);
    });
}

function flushSet(monitor) {
    if (monitor.setInFlight || monitor.pendingPercent === null || !monitor.key)
        return;
    const percent = monitor.pendingPercent;
    monitor.pendingPercent = null;
    monitor.setInFlight = true;
    runCli(monitorArguments(monitor, 'set', String(percent)), (state, error) => {
        monitor.setInFlight = false;
        if (monitor.pendingPercent !== null) {
            // A newer value arrived meanwhile; send it instead of showing a stale one.
            if (monitor.debounceId === null)
                flushSet(monitor);
            return;
        }
        if (monitor.debounceId !== null)
            return;
        applyState(monitor, state, error);
    });
}

function cancelDebounce(monitor) {
    if (monitor.debounceId !== null) {
        GLib.source_remove(monitor.debounceId);
        monitor.debounceId = null;
    }
}

function requestPercent(monitor, percent, immediate) {
    monitor.generation += 1;
    monitor.lastPercent = percent;
    monitor.pendingPercent = percent;
    assignSliders(monitor, percent);
    showPercent(monitor);
    cancelDebounce(monitor);
    if (immediate) {
        flushSet(monitor);
        return;
    }
    monitor.debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DEBOUNCE_MS, () => {
        monitor.debounceId = null;
        flushSet(monitor);
        return GLib.SOURCE_REMOVE;
    });
}

function setValue(monitor, value) {
    if (!monitor.key)
        return;
    requestPercent(monitor, clampPercent(Math.round(value * 100)), false);
}

// -- menu rows ------------------------------------------------------------

function createSpacer() {
    const spacer = new PopupMenu.PopupBaseMenuItem({
        reactive: false,
        activate: false,
        can_focus: false,
        hover: false,
    });
    spacer.style = 'padding: 0; border: 0;';
    spacer.height = SPACER_HEIGHT;
    return spacer;
}

// In the system menu the icon and ornament column line our slider up with
// GNOME's own brightness slider. The top-bar menu drops both so the slider
// starts at the menu's left edge.
function createSliderItem(title, withIcon, monitor) {
    const item = new PopupMenu.PopupBaseMenuItem({ activate: false });
    if (!withIcon)
        item.setOrnament(PopupMenu.Ornament.HIDDEN);
    const box = new St.BoxLayout({
        vertical: true,
        x_expand: true,
        style: `spacing: ${LABEL_SLIDER_GAP}px;`,
    });
    const label = new St.Label({ text: title });
    const slider = new StepSlider(1.0);
    slider.accessible_name = title;

    box.add_child(label);
    box.add_child(slider);
    if (withIcon) {
        item.add_child(new St.Icon({
            icon_name: 'display-brightness-symbolic',
            style_class: 'popup-menu-icon',
        }));
    }
    item.add_child(box);

    item.connect('key-press-event', (actor, event) => slider.emit('key-press-event', event));
    const signalId = slider.connect('notify::value', () => {
        if (!updating)
            setValue(monitor, slider.value);
    });
    return { item, slider, label, signalId };
}

function addQuickRows() {
    if (!quickMenu)
        return;
    let index = QUICK_FIRST_ROW;
    for (const monitor of monitors.values()) {
        monitor.quick = createSliderItem(titleFor(monitor), true, monitor);
        quickMenu.addMenuItem(monitor.quick.item, index);
        index += 1;
    }
}

function addPanelRows() {
    if (!panelButton)
        return;
    for (const monitor of monitors.values()) {
        monitor.panel = createSliderItem(titleFor(monitor), false, monitor);
        panelButton.menu.addMenuItem(monitor.panel.item);
    }
}

function removeRows(kind) {
    for (const monitor of monitors.values()) {
        if (monitor[kind]) {
            monitor[kind].item.destroy();
            monitor[kind] = null;
        }
    }
}

// -- first run ------------------------------------------------------------

// Once after installing: if no monitor answers over DDC/CI, point the user to
// the setup guide in the preferences window.
function showSetupNotice(displays) {
    if (settings.get_boolean('setup-notice-shown'))
        return;
    settings.set_boolean('setup-notice-shown', true);
    if (displays.some(display => typeof display.ddc_number === 'number'))
        return;

    noticeSource = new MessageTray.Source('External Monitor Brightness',
        'display-brightness-symbolic');
    noticeSignalId = noticeSource.connect('destroy', () => {
        noticeSource = null;
        noticeSignalId = null;
    });
    Main.messageTray.add(noticeSource);
    const notification = new MessageTray.Notification(noticeSource,
        'Finish setting up External Monitor Brightness',
        "A one-time setup is needed to control your monitor's real brightness.");
    notification.addAction('Show setup steps', () => ExtensionUtils.openPrefs());
    noticeSource.showNotification(notification);
}

// -- discovery ------------------------------------------------------------

function retireMonitor(monitor) {
    monitor.dead = true;
    cancelDebounce(monitor);
}

// Make the menus match the detected displays. Unchanged monitors keep their
// state and rows; any change in the set of monitors rebuilds the rows.
function reconcile(displays) {
    const wanted = displays.length ? displays : [{ key: null, label: DEFAULT_TITLE }];
    const sameSet = monitors.size === wanted.length &&
        Array.from(monitors.keys()).every((id, i) => id === monitorId(wanted[i].key));
    if (sameSet) {
        wanted.forEach(display => {
            monitors.get(monitorId(display.key)).label = display.label || display.key;
        });
        renderAll();
        return;
    }

    const next = new Map();
    for (const display of wanted) {
        const id = monitorId(display.key);
        const label = display.label || display.key || DEFAULT_TITLE;
        const existing = monitors.get(id);
        if (existing) {
            existing.label = label;
            next.set(id, existing);
        } else {
            next.set(id, makeMonitor(display.key, label));
        }
    }

    removeRows('quick');
    removeRows('panel');
    for (const [id, monitor] of monitors) {
        if (!next.has(id))
            retireMonitor(monitor);
    }
    monitors = next;
    addQuickRows();
    addPanelRows();
    renderAll();
}

function discoveryFailed(error) {
    log(`External Monitor Brightness: cannot list displays: ${error}`);
    discoveryFailures += 1;
    if (/No external monitor/i.test(error || '')) {
        reconcile([]);
        setText(monitors.values().next().value, 'No external monitor found');
        showSetupNotice([]);
    } else if (monitors.size === 1 && !monitors.values().next().value.key) {
        setText(monitors.values().next().value,
            discoveryFailures > QUIET_FAILURES ? 'Not responding' : 'Syncing…');
    }
    scheduleRetry();
}

function refreshAll() {
    if (discoverInFlight)
        return;
    discoverInFlight = true;
    runCli(['list'], (state, error) => {
        discoverInFlight = false;
        if (error || !state || !Array.isArray(state.displays)) {
            discoveryFailed(error || 'unexpected output');
            return;
        }
        discoveryFailures = 0;
        showSetupNotice(state.displays);
        reconcile(state.displays);
        for (const monitor of monitors.values())
            refresh(monitor);
    });
}

// -- menus ----------------------------------------------------------------

function unwatchMenu(menu) {
    menuSignals = menuSignals.filter(([object, id]) => {
        if (object !== menu)
            return true;
        try {
            object.disconnect(id);
        } catch (error) {
            logError(error, 'External Monitor Brightness: signal cleanup');
        }
        return false;
    });
}

function watchMenu(menu) {
    const id = menu.connect('open-state-changed', (source, open) => {
        if (open) {
            retryDelay = RETRY_MS;
            refreshAll();
        } else if (!anyMenuOpen()) {
            clearRetry();
        }
    });
    menuSignals.push([menu, id]);
}

function injectQuickSettings() {
    const aggregate = Main.panel.statusArea.aggregateMenu;
    const brightness = aggregate && aggregate._brightness;
    if (!brightness || !brightness.menu)
        return false;

    quickMenu = brightness.menu;
    quickSpacer = createSpacer();
    brightness.menu.addMenuItem(quickSpacer, 1);
    addQuickRows();
    watchMenu(brightness.menu);
    return true;
}

function createPanelButton() {
    panelButton = new PanelMenu.Button(MENU_ALIGNMENT, 'External Monitor Brightness', false);
    panelButton.style = `-natural-hpadding: ${PANEL_HPADDING}px; -minimum-hpadding: ${PANEL_HPADDING}px;`;
    // Like GNOME's own indicators: this box class removes the icon's extra
    // side margins in the top bar.
    const iconBox = new St.BoxLayout({ style_class: 'panel-status-menu-box' });
    iconBox.add_child(new St.Icon({
        icon_name: 'display-brightness-symbolic',
        style_class: 'system-status-icon',
    }));
    panelButton.add_child(iconBox);

    panelSpacer = createSpacer();
    panelSpacer.setOrnament(PopupMenu.Ornament.HIDDEN);
    panelButton.menu.addMenuItem(panelSpacer);
    addPanelRows();

    Main.panel.addToStatusArea(STATUS_ROLE, panelButton);
    watchMenu(panelButton.menu);
}

function removeQuickSettings() {
    if (quickMenu) {
        unwatchMenu(quickMenu);
        quickMenu = null;
    }
    removeRows('quick');
    if (quickSpacer) {
        quickSpacer.destroy();
        quickSpacer = null;
    }
}

function destroyPanelButton() {
    if (!panelButton)
        return;
    unwatchMenu(panelButton.menu);
    removeRows('panel');
    panelSpacer = null;
    // Destroying the button also removes it from Main.panel.statusArea.
    panelButton.destroy();
    panelButton = null;
}

// Show exactly the controls chosen in the settings (set from the GUI, the
// preferences window or dconf Editor); called on enable and whenever a
// setting changes.
function syncVisibility() {
    if (!enabled || !settings)
        return;
    let added = false;

    if (settings.get_boolean('show-system-menu')) {
        if (!quickMenu) {
            try {
                added = injectQuickSettings() || added;
            } catch (error) {
                logError(error, 'External Monitor Brightness: system menu unavailable');
                removeQuickSettings();
            }
        }
    } else {
        removeQuickSettings();
    }

    if (settings.get_boolean('show-panel-icon')) {
        if (!panelButton) {
            try {
                createPanelButton();
                added = true;
            } catch (error) {
                logError(error, 'External Monitor Brightness: panel icon unavailable');
                destroyPanelButton();
            }
        }
    } else {
        destroyPanelButton();
    }

    if (!added)
        return;
    // Show the last known values at once, then detect and read the current ones.
    renderAll();
    refreshAll();
}

function init() {
}

function enable() {
    enabled = true;
    monitors = new Map([[monitorId(null), makeMonitor(null, DEFAULT_TITLE)]]);
    discoverInFlight = false;
    discoveryFailures = 0;
    retryDelay = RETRY_MS;
    settings = ExtensionUtils.getSettings();
    settingsSignals = ['changed::show-system-menu', 'changed::show-panel-icon']
        .map(signal => settings.connect(signal, () => syncVisibility()));
    syncVisibility();
}

function disable() {
    enabled = false;
    // GNOME disables extensions on screen lock. Don't drop a value the user
    // just chose: send it fire-and-forget. A write that is already running
    // finishes on its own; we only stop waiting for its output.
    for (const monitor of monitors.values()) {
        if (monitor.pendingPercent === null || !monitor.key)
            continue;
        try {
            Gio.Subprocess.new(['python3', CLI, '--display', monitor.key, 'set', String(monitor.pendingPercent)],
                Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE);
        } catch (error) {
            logError(error, 'External Monitor Brightness: cannot save pending value');
        }
    }
    clearRetry();
    for (const cancellable of cancellables)
        cancellable.cancel();
    cancellables = new Set();
    if (settings) {
        for (const id of settingsSignals)
            settings.disconnect(id);
        settingsSignals = [];
        settings = null;
    }
    removeQuickSettings();
    destroyPanelButton();
    if (noticeSource) {
        noticeSource.disconnect(noticeSignalId);
        noticeSignalId = null;
        noticeSource.destroy();
        noticeSource = null;
    }
    for (const [object, id] of menuSignals) {
        try {
            object.disconnect(id);
        } catch (error) {
            logError(error, 'External Monitor Brightness: signal cleanup');
        }
    }
    menuSignals = [];
    for (const monitor of monitors.values())
        retireMonitor(monitor);
    monitors = null;
}
