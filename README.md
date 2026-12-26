![Detail page of a Nest Protect device](https://github.com/iMicknl/ha-nest-protect/assets/1424596/8fd15c57-2a9c-4c20-8c8f-65a526573d1e)

[![hacs_badge](https://img.shields.io/badge/HACS-Default-orange.svg)](https://github.com/hacs/integration)
[![GitHub release](https://img.shields.io/github/release/iMicknl/ha-nest-protect.svg)](https://GitHub.com/iMicknl/ha-nest-protect/releases/)
[![HA integration usage](https://img.shields.io/badge/dynamic/json?color=41BDF5&logo=home-assistant&label=integration%20usage&suffix=%20installs&cacheSeconds=15600&url=https://analytics.home-assistant.io/custom_integrations.json&query=$.nest_protect.total)](https://analytics.home-assistant.io/custom_integrations.json)

# Nest Protect integration for Home Assistant

Custom component for Home Assistant to interact with Nest Protect devices. Google SDM doesn't support Nest Protect devices, so the core [Nest integration](https://www.home-assistant.io/integrations/nest/) won't work for Nest Protect.

This version signs in as the **Google Home** app and reads Protects from Google Home's Foyer API. `home.nest.com` is being deprecated, and this integration no longer offers Nest cookies or a master token.

It adds smoke and CO status, alarm hushed, online, battery health, battery level and the replacement date. Google Home does not send settings or the extra Nest diagnostics, so those entities are not created. An existing entry keeps its devices and history; leftover Nest entities stay in the registry as unavailable until you delete them.

## Known limitations

- Only Google Accounts are supported, there is no plan to support legacy Nest accounts
- Sign-in uses the Google Home app flow. Google can change or block that unofficial flow at any time.
- Google Home is read-only for Protects. Pathlight, heads-up, steam check, nightly promise, night-light brightness, occupancy, heat status, line power, component tests, Nest × Yale locks and Nest temperature sensors are not available.
- Don't rely on this as your only smoke or CO alert: the Protect itself is the alarm.

## Installation

You can install this integration via [HACS](#hacs) or [manually](#manual).

### HACS

Search for the Nest Protect integration and choose install, then reboot Home Assistant. Configure the Nest Protect integration either via the integrations page or press the blue button below.


[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=nest_protect)

### Manual

Copy the `custom_components/nest_protect` to your custom_components folder and reboot Home Assistant. Configure the Nest Protect integration either via the integrations page or press the blue button below.


[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=nest_protect)

## Authentication

> [!WARNING]
> This signs in as the Google Home app and uses an unofficial Google service, which Google might change or block at any time. Don't rely on it as your only smoke or CO alert: the Protect itself is the alarm.

Home Assistant signs in as the **Google Home** app and reads your Protects from Google Home. Home Assistant stores a refresh token for that Google Home sign-in, in its configuration and backups.

The Nest iOS OAuth client can disappear when Google retires the Nest app. This sign-in uses the Google Home / Chromecast client instead.

The setup form offers two ways to finish the same Google Home sign-in:

- **Use the Chrome Extension** — the extension captures the callback Google tries to send to the Google Home app.
- **Enter the callback manually** — you copy that callback from the browser Network tab.

A normal browser window is enough. If Google rejects the sign-in, try again in a private / Incognito window. On desktop the Google page can stay stuck on loading after sign-in. That is normal: Google tries to hand the result back to the Google Home app with the `com.google.sso.…` scheme, and a desktop browser has no handler for it. The Console then shows `Failed to launch 'com.google.sso.…' because the scheme does not have a registered handler.`

### Nest Auth Helper extension

The **Nest Auth Helper** extension captures the Google Home callback.

1. Download or unzip `nest-auth-helper.zip` and load it:
   - **Chrome/Edge**: go to `chrome://extensions`, enable **Developer mode**, and click **Load unpacked**.
   - **Firefox**: go to `about:debugging` → **This Firefox** → **Load Temporary Add-on**, and select `manifest.json`.
1. In Home Assistant, choose **Use the Chrome Extension**.
1. Click the extension icon → **Capture Google Home callback**.
1. Open the sign-in link from the Home Assistant form.
1. Sign in with the Google account that has your Protects, and allow access.
1. When the page stays on loading, open the extension again, copy the callback, and paste it into Home Assistant.
1. If you start a capture and don't finish it, open the extension and click **Cancel**.

If Google rejects the sign-in, enable **Allow in Incognito** for the extension and repeat the flow in a private / Incognito window.

The callback is the `com.google.sso.…:/authCallback` address with the one-time `authorization_code`. Home Assistant exchanges it for the Google Home refresh token. Keep the extension installed if you need to sign in again.

### Manual: Network Location

If you prefer not to use the extension:

1. In Home Assistant, choose **Enter the callback manually**.
1. Open the sign-in link.
1. Open Developer Tools and select the **Network** tab.
1. Sign in with the Google account that has your Protects, and allow access.
1. When the page stays on loading, copy the **Location** value that starts with `com.google.sso.` and contains `authCallback`.
1. Paste that value into Home Assistant within a few minutes.

If Google rejects the sign-in, try again in a private / Incognito window.

To switch an existing entry, go to **Settings → Devices & services → Nest Protect**, open the entry's menu (⋮) and choose **Reconfigure**, or use the re-authentication prompt. Home Assistant matches your Protects by the device ID that Nest gave them, so their devices, entities and history are kept. If it can't match them, it changes nothing.

Google Home sends less than Nest did. Foyer is read-only for Protects, and this integration no longer uses the Nest API. An entry has the following for each Protect:

- Smoke and CO status and alarm state. A state that Google doesn't send, or that the integration doesn't recognise, is unknown and never OK. An alarm is always an emergency, because Google Home doesn't tell a warning or a test apart.
- Alarm hushed, online, battery health and replacement date.
- Battery level and voltage. Google Home rounds the voltage down to 0.1 V, so the level can be about 10 percentage points out. The voltage sensor is disabled by default; leave it in the registry.

It doesn't have the following. A new setup never creates them. If you switch an existing entry, Home Assistant keeps the old registry rows and they show as **unavailable** (restored):

- Settings: pathlight, pathlight always on, night-light brightness, nightly promise, heads-up and steam check.
- Heat status, occupancy, line power, removed from base, CO previous peak, component tests and the dates of the last tests.
- The home's safety warnings and failures.
- Temperature sensors and Nest × Yale locks.

Those leftover entities do not come back. Reloading the integration does not delete them.

### Clean up leftover entities

1. Open **Settings → Devices & services → Entities**.
2. Filter **Integration** to Nest Protect and **Status** to Unavailable.
3. Select those entities and choose **Remove selected** / **Delete**.

You can also open a Protect device, click an unavailable entity, and delete it there. Leave the smoke, CO, online, battery and replace-by entities, and the disabled battery-voltage sensors. Battery Notes entities (`Battery+`, `Battery type`, …) belong to another integration; do not delete those.

Home Assistant asks for the state of your Protects every 30 seconds. If Google leaves one Protect's readings out of three answers in a row, its entities become unknown. If there's no answer at all for five minutes, all the entities become unavailable.

## Advanced

Feel free to [create an issue on GitHub](https://github.com/iMicknl/ha-nest-protect/issues/new/choose) if you find an issue or if you have a suggestion. It is always helpful to download the diagnostics information and to include debug logging.

### Enable debug logging

The [logger](https://www.home-assistant.io/integrations/logger/) integration lets you define the level of logging activities in Home Assistant. Turning on debug mode will show more information about unsupported devices in your logbook.

```
logger:
  default: critical
  logs:
    custom_components.nest_protect: debug
```

## Credits

Based on the research and implementation of [homebridge-nest](https://github.com/chrisjshull/homebridge-nest).
