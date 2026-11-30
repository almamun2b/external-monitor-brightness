/* External Monitor Brightness - GNOME Shell 42 extension
 * Adds a slider to the system menu and a top-bar icon with its own menu.
 * All work is delegated to the bundled brightness.py CLI.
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
const SPACER_HEIGHT = 10;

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
let debounceId = null;
let retryId = null;
let quickSpacer = null;
let quickItem = null;
let quickSlider = null;
let quickSliderSignal = null;
let quickLabel = null;
let panelButton = null;
let panelSpacer = null;
let panelSlider = null;
let panelSliderSignal = null;
let panelLabel = null;
let menuSignals = [];

function runCli(argumentsList, callback) {
    if (!enabled) {
        return;
    }

    const argv = ['python3', CLI, '--json'].concat(argumentsList);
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

    process.communicate_utf8_async(null, null, (source, result) => {
        try {
            const [, stdout, stderr] = source.communicate_utf8_finish(result);
            if (!source.get_successful()) {
                callback(null, (stderr || 'CLI failed').trim());
                return;
            }
            callback(JSON.parse(stdout.trim()), null);
        } catch (error) {
            logError(error, 'External Monitor Brightness: CLI error');
            callback(null, String(error));
        }
    });
}

function setLabels(text) {
    if (quickLabel)
        quickLabel.text = `External monitor: ${text}`;
    if (panelLabel)
        panelLabel.text = `External monitor: ${text}`;
}

function applyState(state, error) {
    if (!enabled)
        return;
    if (error || !state) {
        if (error)
            log(`External Monitor Brightness: CLI error: ${error}`);
        setLabels('Syncing…');
        if (retryId !== null)
            GLib.source_remove(retryId);
        retryId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, RETRY_MS, () => {
            retryId = null;
            if (enabled)
                refresh();
            return GLib.SOURCE_REMOVE;
        });
        return;
    }
    if (retryId !== null) {
        GLib.source_remove(retryId);
        retryId = null;
    }

    const actual = Math.max(0, Math.min(100, Number(state.value) || 0));
    const sliderValue = actual / 100;

    // A stale debounced change or a late notify::value must never write a
    // programmatic slider update back to the monitor.
    if (debounceId !== null) {
        GLib.source_remove(debounceId);
        debounceId = null;
    }
    const assign = (slider, signalId) => {
        if (!slider)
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

    const mode = state.mode_label || (state.mode === 'ddc' ? 'Hardware DDC/CI' : 'Software gamma');
    setLabels(`${actual}% · ${mode}`);
}

function refresh() {
    runCli(['get'], applyState);
}

function setValue(value) {
    const percent = Math.max(0, Math.min(100, Math.round(value * 100)));
    if (debounceId !== null) {
        GLib.source_remove(debounceId);
        debounceId = null;
    }
    debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DEBOUNCE_MS, () => {
        debounceId = null;
        runCli(['set', String(percent)], applyState);
        return GLib.SOURCE_REMOVE;
    });
}

function stepBrightness(delta) {
    runCli([delta >= 0 ? 'up' : 'down', String(Math.abs(delta))], applyState);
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

function createSliderItem(title) {
    const item = new PopupMenu.PopupBaseMenuItem({ activate: false });
    const icon = new St.Icon({
        icon_name: 'display-brightness-symbolic',
        style_class: 'popup-menu-icon',
    });
    const box = new St.BoxLayout({ vertical: true, x_expand: true });
    const label = new St.Label({ text: title });
    const slider = new StepSlider(1.0);
    slider.accessible_name = title;

    box.add_child(label);
    box.add_child(slider);
    item.add(icon);
    item.add_child(box);

    item.connect('key-press-event', (actor, event) => slider.emit('key-press-event', event));
    const signalId = slider.connect('notify::value', () => {
        if (!updating)
            setValue(slider.value);
    });
    return { item, slider, label, signalId };
}

function watchMenu(menu) {
    const id = menu.connect('open-state-changed', (source, open) => {
        if (open)
            refresh();
    });
    menuSignals.push([menu, id]);
}

function injectQuickSettings() {
    const aggregate = Main.panel.statusArea.aggregateMenu;
    const brightness = aggregate && aggregate._brightness;
    if (!brightness || !brightness.menu)
        return false;

    quickSpacer = createSpacer();
    brightness.menu.addMenuItem(quickSpacer, 1);

    const created = createSliderItem('External monitor');
    quickItem = created.item;
    quickSlider = created.slider;
    quickSliderSignal = created.signalId;
    quickLabel = created.label;
    brightness.menu.addMenuItem(quickItem, 2);
    watchMenu(brightness.menu);
    return true;
}

function createPanelButton() {
    panelButton = new PanelMenu.Button(0.0, 'External Monitor Brightness', false);
    const icon = new St.Icon({
        icon_name: 'display-brightness-symbolic',
        style_class: 'system-status-icon',
    });
    panelButton.add_child(icon);

    panelSpacer = createSpacer();
    panelButton.menu.addMenuItem(panelSpacer);

    const created = createSliderItem('External monitor');
    panelSlider = created.slider;
    panelSliderSignal = created.signalId;
    panelLabel = created.label;
    panelButton.menu.addMenuItem(created.item);

    const increase = new PopupMenu.PopupMenuItem('Increase 1%');
    const decrease = new PopupMenu.PopupMenuItem('Decrease 1%');
    increase.connect('activate', () => stepBrightness(1));
    decrease.connect('activate', () => stepBrightness(-1));
    panelButton.menu.addMenuItem(increase);
    panelButton.menu.addMenuItem(decrease);

    Main.panel.addToStatusArea(STATUS_ROLE, panelButton);
    watchMenu(panelButton.menu);
}

function enable() {
    enabled = true;
    try {
        injectQuickSettings();
    } catch (error) {
        logError(error, 'External Monitor Brightness: system menu unavailable');
    }
    try {
        createPanelButton();
    } catch (error) {
        logError(error, 'External Monitor Brightness: panel icon unavailable');
    }
    refresh();
}

function disable() {
    enabled = false;
    if (debounceId !== null) {
        GLib.source_remove(debounceId);
        debounceId = null;
    }
    if (retryId !== null) {
        GLib.source_remove(retryId);
        retryId = null;
    }
    for (const [object, id] of menuSignals) {
        try {
            object.disconnect(id);
        } catch (error) {
            logError(error, 'External Monitor Brightness: signal cleanup');
        }
    }
    menuSignals = [];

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
    if (panelButton) {
        Main.panel.statusArea[STATUS_ROLE] = null;
        panelButton.destroy();
        panelButton = null;
        panelSpacer = null;
        panelSlider = null;
        panelSliderSignal = null;
        panelLabel = null;
    }
}
