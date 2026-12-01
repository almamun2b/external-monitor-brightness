/* External Monitor Brightness - GNOME Shell 42 extension
 * Adds a slider to the system menu and/or a top-bar icon with its own menu;
 * which ones are shown follows the show-system-menu / show-panel-icon
 * settings (set from the GUI or dconf Editor) and updates live.
 * All work is delegated to the bundled brightness.py CLI.
 *
 * Writes are serialized: at most one `set` runs at a time and, while it
 * runs, only the newest requested value is kept. Reads never overwrite a
 * value the user has just chosen.
 */

const { Clutter, GLib, Gio, GObject, St } = imports.gi;
const Main = imports.ui.main;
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

// A menu item that runs its action without closing the menu, so the user can
// click Increase/Decrease repeatedly.
const StepMenuItem = GObject.registerClass(
    class StepMenuItem extends PopupMenu.PopupBaseMenuItem {
        _init(text, action) {
            super._init();
            this.setOrnament(PopupMenu.Ornament.HIDDEN);
            this._action = action;
            this.label = new St.Label({
                text,
                y_expand: true,
                y_align: Clutter.ActorAlign.CENTER,
            });
            this.add_child(this.label);
            this.label_actor = this.label;
        }

        activate(_event) {
            this._action();
        }
    }
);

let enabled = false;
let updating = false;
let debounceId = null;
let retryId = null;
let retryDelay = RETRY_MS;
let failures = 0;
let cancellables = new Set();

// Request state.
let lastPercent = null;
let lastMode = null;
let pendingPercent = null;
let setInFlight = false;
let getInFlight = false;
let userGeneration = 0;

let quickMenu = null;
let quickSpacer = null;
let quickItem = null;
let quickSlider = null;
let quickSliderSignal = null;
let quickLabel = null;
let panelButton = null;
let panelSlider = null;
let panelSliderSignal = null;
let panelLabel = null;
let menuSignals = [];
let settings = null;
let settingsSignals = [];

function clampPercent(value) {
    return Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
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

function setLabels(text) {
    if (quickLabel)
        quickLabel.text = `External monitor: ${text}`;
    if (panelLabel)
        panelLabel.text = `External monitor: ${text}`;
}

function showPercent(percent) {
    setLabels(lastMode ? `${percent}% · ${lastMode}` : `${percent}%`);
}

// Move both sliders without emitting notify::value back into setValue().
function assignSliders(actual) {
    const sliderValue = actual / 100;
    const assign = (slider, signalId) => {
        if (!slider || Math.abs(slider.value - sliderValue) < 0.0001)
            return;
        if (signalId !== null)
            slider.block_signal_handler(signalId);
        slider.value = sliderValue;
        if (signalId !== null)
            slider.unblock_signal_handler(signalId);
    };
    updating = true;
    assign(quickSlider, quickSliderSignal);
    assign(panelSlider, panelSliderSignal);
    updating = false;
}

function userBusy() {
    return setInFlight || pendingPercent !== null || debounceId !== null;
}

function anyMenuOpen() {
    return menuSignals.some(([menu]) => menu.isOpen);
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
    clearRetry();
    if (!enabled || !anyMenuOpen())
        return;
    retryId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, retryDelay, () => {
        retryId = null;
        if (enabled)
            refresh();
        return GLib.SOURCE_REMOVE;
    });
    retryDelay = Math.min(retryDelay * 2, RETRY_MAX_MS);
}

function applyState(state, error) {
    if (!enabled)
        return;
    if (error || !state) {
        if (error)
            log(`External Monitor Brightness: CLI error: ${error}`);
        failures += 1;
        setLabels(failures > QUIET_FAILURES ? 'Not responding' : 'Syncing…');
        scheduleRetry();
        return;
    }
    clearRetry();
    retryDelay = RETRY_MS;
    failures = 0;

    const actual = clampPercent(state.value);
    lastPercent = actual;
    lastMode = state.mode_label || (state.mode === 'ddc' ? 'Hardware DDC/CI' : 'Software gamma');
    assignSliders(actual);
    showPercent(actual);
}

function refresh() {
    if (getInFlight || userBusy())
        return;
    const generation = userGeneration;
    getInFlight = true;
    runCli(['get'], (state, error) => {
        getInFlight = false;
        // Drop reads that started before the user picked a new value.
        if (generation !== userGeneration || userBusy())
            return;
        applyState(state, error);
    });
}

function flushSet() {
    if (setInFlight || pendingPercent === null)
        return;
    const percent = pendingPercent;
    pendingPercent = null;
    setInFlight = true;
    runCli(['set', String(percent)], (state, error) => {
        setInFlight = false;
        if (pendingPercent !== null) {
            // A newer value arrived meanwhile; send it instead of showing a stale one.
            if (debounceId === null)
                flushSet();
            return;
        }
        if (debounceId !== null)
            return;
        applyState(state, error);
    });
}

function cancelDebounce() {
    if (debounceId !== null) {
        GLib.source_remove(debounceId);
        debounceId = null;
    }
}

function requestPercent(percent, immediate) {
    userGeneration += 1;
    lastPercent = percent;
    pendingPercent = percent;
    assignSliders(percent);
    showPercent(percent);
    cancelDebounce();
    if (immediate) {
        flushSet();
        return;
    }
    debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DEBOUNCE_MS, () => {
        debounceId = null;
        flushSet();
        return GLib.SOURCE_REMOVE;
    });
}

function setValue(value) {
    requestPercent(clampPercent(Math.round(value * 100)), false);
}

function stepBrightness(delta) {
    if (lastPercent !== null) {
        const target = clampPercent(lastPercent + delta);
        if (target !== lastPercent || pendingPercent !== null)
            requestPercent(target, true);
        return;
    }
    // Brightness not read yet: let the CLI read and step in one call.
    if (userBusy())
        return;
    userGeneration += 1;
    setInFlight = true;
    runCli([delta >= 0 ? 'up' : 'down', String(Math.abs(delta))], (state, error) => {
        setInFlight = false;
        if (pendingPercent !== null) {
            flushSet();
            return;
        }
        applyState(state, error);
    });
}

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
// starts at the menu's left edge, like the Increase/Decrease items.
function createSliderItem(title, withIcon) {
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
            setValue(slider.value);
    });
    return { item, slider, label, signalId };
}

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
            refresh();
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

    const created = createSliderItem('External monitor', true);
    quickItem = created.item;
    quickSlider = created.slider;
    quickSliderSignal = created.signalId;
    quickLabel = created.label;
    brightness.menu.addMenuItem(quickItem, 2);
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

    const spacer = createSpacer();
    spacer.setOrnament(PopupMenu.Ornament.HIDDEN);
    panelButton.menu.addMenuItem(spacer);

    const created = createSliderItem('External monitor', false);
    panelSlider = created.slider;
    panelSliderSignal = created.signalId;
    panelLabel = created.label;
    panelButton.menu.addMenuItem(created.item);

    panelButton.menu.addMenuItem(new StepMenuItem('Increase 1%', () => stepBrightness(1)));
    panelButton.menu.addMenuItem(new StepMenuItem('Decrease 1%', () => stepBrightness(-1)));

    Main.panel.addToStatusArea(STATUS_ROLE, panelButton);
    watchMenu(panelButton.menu);
}

function removeQuickSettings() {
    if (quickMenu) {
        unwatchMenu(quickMenu);
        quickMenu = null;
    }
    if (quickSpacer) {
        quickSpacer.destroy();
        quickSpacer = null;
    }
    if (quickItem) {
        quickItem.destroy();
        quickItem = null;
        quickSlider = null;
        quickSliderSignal = null;
        quickLabel = null;
    }
}

function destroyPanelButton() {
    if (!panelButton)
        return;
    unwatchMenu(panelButton.menu);
    // Destroying the button also removes it from Main.panel.statusArea.
    panelButton.destroy();
    panelButton = null;
    panelSlider = null;
    panelSliderSignal = null;
    panelLabel = null;
}

// Show exactly the controls chosen in the settings (set from the GUI or
// dconf Editor); called on enable and whenever a setting changes.
function syncVisibility() {
    if (!enabled || !settings)
        return;
    let added = false;

    if (settings.get_boolean('show-system-menu')) {
        if (!quickItem) {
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
    // Show the last known value at once, then read the current one.
    if (lastPercent !== null) {
        assignSliders(lastPercent);
        showPercent(lastPercent);
    }
    refresh();
}

function resetRequestState() {
    lastPercent = null;
    lastMode = null;
    pendingPercent = null;
    setInFlight = false;
    getInFlight = false;
    userGeneration = 0;
    retryDelay = RETRY_MS;
    failures = 0;
}

function init() {
}

function enable() {
    enabled = true;
    resetRequestState();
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
    if (pendingPercent !== null) {
        try {
            Gio.Subprocess.new(['python3', CLI, 'set', String(pendingPercent)],
                Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE);
        } catch (error) {
            logError(error, 'External Monitor Brightness: cannot save pending value');
        }
    }
    cancelDebounce();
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
    for (const [object, id] of menuSignals) {
        try {
            object.disconnect(id);
        } catch (error) {
            logError(error, 'External Monitor Brightness: signal cleanup');
        }
    }
    menuSignals = [];
    resetRequestState();
}
