/* External Monitor Brightness - preferences (GNOME Shell 42)
 * Chooses which controls the extension shows; changes apply live.
 */

const { Adw, Gio, Gtk } = imports.gi;
const ExtensionUtils = imports.misc.extensionUtils;

function init() {
}

function addSwitchRow(group, settings, key, title, subtitle) {
    const row = new Adw.ActionRow({ title, subtitle });
    const toggle = new Gtk.Switch({ valign: Gtk.Align.CENTER });
    settings.bind(key, toggle, 'active', Gio.SettingsBindFlags.DEFAULT);
    row.add_suffix(toggle);
    row.activatable_widget = toggle;
    group.add(row);
}

function fillPreferencesWindow(window) {
    const settings = ExtensionUtils.getSettings();
    const page = new Adw.PreferencesPage();
    const group = new Adw.PreferencesGroup({
        title: 'Show in GNOME',
        description: 'Brightness control requires ddcutil and DDC/CI enabled in the monitor menu. ' +
            'Without it, software dimming is used on X11.',
    });

    addSwitchRow(group, settings, 'show-system-menu', 'System menu slider',
        "Slider below GNOME's brightness slider in the top-right system menu");
    addSwitchRow(group, settings, 'show-panel-icon', 'Top-bar icon',
        'Brightness icon in the top bar with its own slider and Increase/Decrease items');

    page.add(group);
    window.add(page);
    // Keep the settings object alive as long as the window.
    window._externalBrightnessSettings = settings;
}
