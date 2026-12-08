/* External Monitor Brightness - preferences (GNOME Shell 42)
 * Works like the standalone app: pick a monitor from the dropdown and change
 * its brightness. Below that, choose which controls the extension shows in
 * GNOME; those changes apply live.
 *
 * Hardware calls go through the bundled brightness.py CLI and never block the
 * window: `--display <key>` selects the monitor, `list` detects them.
 */

const { Adw, Gio, GLib, Gtk, Pango } = imports.gi;
const ExtensionUtils = imports.misc.extensionUtils;

const Me = ExtensionUtils.getCurrentExtension();
const CLI = GLib.build_filenamev([Me.path, 'brightness.py']);
const DEBOUNCE_MS = 180;
const STEP = 1;
// The package installs ddcutil and the permission rule that hardware control needs.
const PACKAGE_URL = `${Me.metadata.url}/releases/latest/download/external-monitor-brightness_all.deb`;
const SETUP_COMMANDS = [
    `wget ${PACKAGE_URL}`,
    'sudo apt install ./external-monitor-brightness_all.deb',
];

function init() {
}

function clampPercent(value) {
    return Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
}

// Run the CLI asynchronously; callback(state, error) gets the parsed JSON.
function runCli(argumentsList, callback) {
    const argv = ['python3', CLI, '--json'].concat(argumentsList);
    let process;
    try {
        process = new Gio.Subprocess({
            argv,
            flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE,
        });
        process.init(null);
    } catch (error) {
        callback(null, String(error));
        return;
    }
    process.communicate_utf8_async(null, null, (source, result) => {
        let stdout, stderr;
        try {
            [, stdout, stderr] = source.communicate_utf8_finish(result);
        } catch (error) {
            callback(null, String(error));
            return;
        }
        if (!source.get_successful()) {
            callback(null, (stderr || 'CLI failed').trim().replace(/^Error:\s*/, ''));
            return;
        }
        let state;
        try {
            state = JSON.parse(stdout.trim());
        } catch (error) {
            callback(null, String(error));
            return;
        }
        callback(state, null);
    });
}

function addSwitchRow(group, settings, key, title, subtitle) {
    const row = new Adw.ActionRow({ title, subtitle });
    const toggle = new Gtk.Switch({ valign: Gtk.Align.CENTER });
    settings.bind(key, toggle, 'active', Gio.SettingsBindFlags.DEFAULT);
    row.add_suffix(toggle);
    row.activatable_widget = toggle;
    group.add(row);
}

function addStep(expander, title, subtitle) {
    const row = new Adw.ActionRow({ title, subtitle });
    expander.add_row(row);
    return row;
}

// A button that opens a web address in the browser.
function addLink(row, label, uri) {
    row.add_suffix(new Gtk.LinkButton({ label, uri, valign: Gtk.Align.CENTER }));
}

// A command the user can select and copy into a terminal.
function addCommand(expander, command) {
    const label = new Gtk.Label({
        label: command,
        selectable: true,
        wrap: true,
        wrap_mode: Pango.WrapMode.WORD_CHAR,
        xalign: 0,
        margin_top: 8,
        margin_bottom: 8,
        margin_start: 12,
        margin_end: 12,
    });
    label.add_css_class('monospace');
    expander.add_row(new Gtk.ListBoxRow({ child: label, activatable: false }));
}

// What to do after installing the extension. Opens by itself while no monitor
// answers over DDC/CI; update(true/false) is called after every detection.
function createSetupGroup() {
    const group = new Adw.PreferencesGroup({ title: 'Setup' });
    const expander = new Adw.ExpanderRow({
        title: 'Setup guide',
        subtitle: 'Checking hardware control…',
    });

    const install = addStep(expander, '1. Install the helper package (Ubuntu, once)',
        'Download it, open the file with Software Install and press Install');
    addLink(install, 'Download', PACKAGE_URL);
    addStep(expander, 'Or install from a terminal', 'Run these two commands');
    SETUP_COMMANDS.forEach(command => addCommand(expander, command));
    addStep(expander, '2. Turn on DDC/CI',
        "Use the buttons on your monitor to open its menu and enable DDC/CI");
    addStep(expander, '3. Check again',
        'Press Refresh below. If it still does not work, log out and back in');

    const help = addStep(expander, 'Full instructions and troubleshooting', '');
    addLink(help, 'Open', `${Me.metadata.url}#readme`);
    group.add(expander);

    function update(hardware) {
        expander.subtitle = hardware
            ? 'Hardware control is working. Nothing else to do'
            : 'Hardware control is not working yet. Follow these steps';
        expander.expanded = !hardware;
    }

    return { group, update };
}

// The app-like brightness controls: monitor dropdown, slider, 1% buttons,
// status line and a button to detect monitors again.
function createBrightnessGroup(window, settings, onDetected) {
    const group = new Adw.PreferencesGroup({
        title: 'Brightness',
        description: 'Choose an external monitor and change its brightness.',
    });

    const model = new Gtk.StringList();
    const comboRow = new Adw.ComboRow({ title: 'Display', model });
    group.add(comboRow);

    const scaleRow = new Adw.ActionRow({ title: 'Brightness' });
    const scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1);
    scale.set_digits(0);
    // The percentage is shown next to the slider; don't draw it twice.
    scale.set_draw_value(false);
    scale.set_hexpand(true);
    scale.set_valign(Gtk.Align.CENTER);
    scale.set_size_request(240, -1);
    const valueLabel = new Gtk.Label({ label: '—', width_chars: 5, valign: Gtk.Align.CENTER });
    scaleRow.add_suffix(scale);
    scaleRow.add_suffix(valueLabel);
    group.add(scaleRow);

    const stepRow = new Adw.ActionRow({
        title: 'Fine adjustment',
        subtitle: `Change by ${STEP}%`,
    });
    const minusButton = new Gtk.Button({ label: `− ${STEP}`, valign: Gtk.Align.CENTER });
    const plusButton = new Gtk.Button({ label: `+ ${STEP}`, valign: Gtk.Align.CENTER });
    stepRow.add_suffix(minusButton);
    stepRow.add_suffix(plusButton);
    group.add(stepRow);

    const statusRow = new Adw.ActionRow({ title: 'Status', subtitle: '' });
    group.add(statusRow);

    const refreshRow = new Adw.ActionRow({
        title: 'Refresh displays',
        subtitle: 'Detect connected monitors again',
    });
    const refreshButton = new Gtk.Button({ label: 'Refresh', valign: Gtk.Align.CENTER });
    refreshRow.add_suffix(refreshButton);
    refreshRow.activatable_widget = refreshButton;
    group.add(refreshRow);

    let displays = [];
    let selectedKey = null;
    let loading = false;
    let loadingCombo = false;
    let dead = false;
    let debounceId = null;
    // Bumped on every user change or display switch; older reads are stale.
    let generation = 0;
    let pendingSet = null;
    let setRunning = false;

    function setStatus(text, isError = false) {
        const escaped = GLib.markup_escape_text(text, -1);
        statusRow.subtitle = isError ? `<b>${escaped}</b>` : escaped;
    }

    function statusFromState(state) {
        let text = `${state.mode_label} · ${state.label}`;
        if (state.warnings && state.warnings.length > 0)
            text += ` · ${state.warnings.join(' ')}`;
        setStatus(text);
    }

    function setControlsSensitive(on) {
        scale.sensitive = on;
        minusButton.sensitive = on;
        plusButton.sensitive = on;
        comboRow.sensitive = on && displays.length > 1;
    }

    function showValue(value) {
        loading = true;
        scale.set_value(value);
        loading = false;
        valueLabel.label = `${value}%`;
    }

    function cancelDebounce() {
        if (debounceId !== null) {
            GLib.source_remove(debounceId);
            debounceId = null;
        }
    }

    function runSet() {
        if (!pendingSet)
            return;
        const { key, value } = pendingSet;
        pendingSet = null;
        setRunning = true;
        runCli(['--display', key, 'set', String(value)], (state, error) => {
            setRunning = false;
            if (pendingSet) {
                // A newer value arrived meanwhile; send it instead of showing a stale one.
                runSet();
                return;
            }
            if (dead || debounceId !== null)
                return;
            if (error)
                setStatus(`Could not set brightness: ${error}`, true);
            else if (key === selectedKey)
                statusFromState(state);
        });
    }

    // Send a value; while a write is running only the newest value is kept.
    function queueSet(value) {
        if (selectedKey === null)
            return;
        generation += 1;
        pendingSet = { key: selectedKey, value };
        if (!setRunning)
            runSet();
    }

    function readValue() {
        if (selectedKey === null)
            return;
        generation += 1;
        const current = generation;
        const key = selectedKey;
        setStatus('Reading brightness…');
        runCli(['--display', key, 'get'], (state, error) => {
            // The user moved the slider or switched display meanwhile.
            if (dead || current !== generation || key !== selectedKey)
                return;
            setControlsSensitive(true);
            if (error) {
                setStatus(`Could not read brightness: ${error}`, true);
                return;
            }
            showValue(clampPercent(state.value));
            statusFromState(state);
        });
    }

    function applyStep(delta) {
        cancelDebounce();
        const target = clampPercent(Math.round(scale.get_value()) + delta);
        showValue(target);
        queueSet(target);
    }

    function reload(rescan) {
        cancelDebounce();
        generation += 1;
        setControlsSensitive(false);
        refreshButton.sensitive = false;
        setStatus('Detecting displays…');
        runCli((rescan ? ['--rescan'] : []).concat(['list']), (state, error) => {
            if (dead)
                return;
            refreshButton.sensitive = true;
            const found = (state && state.displays) || [];
            onDetected(found.some(display => typeof display.ddc_number === 'number'));
            loadingCombo = true;
            model.splice(0, model.get_n_items(), []);
            if (error || !state || !Array.isArray(state.displays) || state.displays.length === 0) {
                displays = [];
                selectedKey = null;
                loadingCombo = false;
                comboRow.sensitive = false;
                valueLabel.label = '—';
                setStatus(error || 'No external monitor found', true);
                return;
            }
            displays = state.displays;
            model.splice(0, 0, displays.map(display => display.label || display.key));
            const remembered = settings.get_string('selected-display');
            let active = displays.findIndex(display => display.key === remembered);
            if (active < 0)
                active = 0;
            comboRow.selected = active;
            selectedKey = displays[active].key;
            loadingCombo = false;
            readValue();
        });
    }

    comboRow.connect('notify::selected', () => {
        if (loadingCombo || displays.length === 0)
            return;
        const display = displays[comboRow.selected];
        if (!display)
            return;
        cancelDebounce();
        selectedKey = display.key;
        settings.set_string('selected-display', display.key);
        readValue();
    });

    scale.connect('value-changed', () => {
        if (loading)
            return;
        const value = clampPercent(scale.get_value());
        valueLabel.label = `${value}%`;
        generation += 1;
        cancelDebounce();
        debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DEBOUNCE_MS, () => {
            debounceId = null;
            queueSet(value);
            return GLib.SOURCE_REMOVE;
        });
    });

    minusButton.connect('clicked', () => applyStep(-STEP));
    plusButton.connect('clicked', () => applyStep(STEP));
    refreshButton.connect('clicked', () => reload(true));

    // Don't lose a value still waiting in the debounce timer when the window closes.
    window.connect('close-request', () => {
        if (debounceId !== null) {
            cancelDebounce();
            queueSet(clampPercent(scale.get_value()));
        }
        dead = true;
        return false;
    });

    setControlsSensitive(false);
    reload(false);
    return group;
}

function fillPreferencesWindow(window) {
    const settings = ExtensionUtils.getSettings();
    const page = new Adw.PreferencesPage();

    const setup = createSetupGroup();
    page.add(setup.group);
    page.add(createBrightnessGroup(window, settings, setup.update));

    const group = new Adw.PreferencesGroup({
        title: 'Show in GNOME',
        description: 'Choose where the brightness sliders appear.',
    });

    addSwitchRow(group, settings, 'show-system-menu', 'System menu sliders',
        "One slider per external monitor below GNOME's brightness slider in the top-right system menu");
    addSwitchRow(group, settings, 'show-panel-icon', 'Top-bar icon',
        'Brightness icon in the top bar; its menu has one slider per external monitor');

    page.add(group);
    window.add(page);
    // Keep the settings object alive as long as the window.
    window._externalBrightnessSettings = settings;
}
