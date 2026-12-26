# Nest Auth Helper — Chrome Extension

Captures the Google Home sign-in callback for the **ha-nest-protect** Home Assistant integration.

## Installation

1. Unzip `nest-auth-helper.zip`
2. Open `chrome://extensions`
3. Enable **Developer mode**
4. Click **Load unpacked** and select the unzipped folder

## Usage

1. In Home Assistant, choose **Use the Chrome Extension**
2. Click the extension icon → **Capture Google Home callback**
3. Open the Home Assistant sign-in link and finish signing in
4. On desktop the Google page can stay stuck on loading. That is normal.
5. Open the extension again, copy the callback, and paste it into Home Assistant

If you start a capture and don't finish signing in, click **Cancel**. The helper otherwise stays on **Waiting...**.

If Google rejects the sign-in, enable **Allow in Incognito** and try again in an Incognito window.

## Permissions

- **webRequest** / **webNavigation** — to see Google's redirect to the Google Home app callback
- **storage** — to keep the captured callback until you copy it
- **Host access** — `accounts.google.com` only

The extension does not transmit any data externally.
