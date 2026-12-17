<!-- markdownlint-disable MD013 -->
# ha-leafstream

<picture><img src="https://raw.githubusercontent.com/funkadelic/ha-leafstream/main/docs/images/hero.png" alt="Leafstream"></picture>

[![Build](https://github.com/funkadelic/ha-leafstream/actions/workflows/tests.yml/badge.svg)](https://github.com/funkadelic/ha-leafstream/actions/workflows/tests.yml)
[![Codecov](https://img.shields.io/codecov/c/github/funkadelic/ha-leafstream?logo=codecov)](https://codecov.io/gh/funkadelic/ha-leafstream)
[![Release](https://img.shields.io/github/release/funkadelic/ha-leafstream.svg)](https://github.com/funkadelic/ha-leafstream/releases)
[![License](https://img.shields.io/github/license/funkadelic/ha-leafstream.svg)](LICENSE)

Leafstream is a Home Assistant integration that bridges WLED and Nanoleaf Essentials lights. Unlike many WLED setups, it works entirely in software, without requiring you to physically connect WLED to the LEDs. It translates WLED's output into Nanoleaf's streaming format, so WLED can take the place of the Nanoleaf app for lighting effects. The Nanoleaf app keeps working too. Pause Leafstream or let WLED go quiet, and the app takes over again. Removing the integration leaves the lights and controller untouched.

<picture><img src="https://raw.githubusercontent.com/funkadelic/ha-leafstream/main/docs/images/demo.webp" alt="A house at night with red, green, and white light moving along the roofline"></picture>

*A WLED effect playing on Nanoleaf Permanent Outdoor Lights through Leafstream. Leafstream drives the roofline lights, not the tree, wreath, or other decorations.*

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=funkadelic&repository=ha-leafstream&category=integration)

## Contents

- [Terms](#terms)
- [What Leafstream does](#what-leafstream-does)
- [Supported Nanoleaf devices](#supported-nanoleaf-devices)
- [Install](#install)
- [Set up](#set-up)
  - [Get a Nanoleaf token](#get-a-nanoleaf-token)
- [WLED setup](#wled-setup)
  - [More than one controller](#more-than-one-controller)
- [Network security](#network-security)
- [Options](#options)
- [Entities](#entities)
- [Automation examples](#automation-examples)
- [When the controller is unreachable](#when-the-controller-is-unreachable)
- [Hands-off after a Nanoleaf app change](#hands-off-after-a-nanoleaf-app-change)
- [With the core Nanoleaf integration](#with-the-core-nanoleaf-integration)
- [Token problems](#token-problems)
- [Repairs](#repairs)
- [Diagnostics](#diagnostics)
- [Remove](#remove)
- [Contributing](#contributing)

## Terms

- **WLED**: free, open-source software that runs on ESP32 and ESP8266 Wi-Fi microcontrollers to control LED strips, matrices, and panels from a phone app or web browser. [WLED on Github](https://github.com/wled/WLED)
- **DDP**: Distributed Display Protocol, a network protocol WLED uses to send pixel colors to another device.
- **Frame**: one snapshot of every light's color. WLED sends many per second, and an effect is a run of frames.
- **Controller**: the part of a Nanoleaf product that is on your network and drives its lights, such as the box the outdoor lights plug into.
- **Puck**: one light on the Nanoleaf Permanent Outdoor Lights. On other models, read it as one separately controlled light. Each one can show its own color.
- **Streaming**: Nanoleaf's mode for taking colors live from another device. Leafstream turns it on when WLED frames arrive, unless Leafstream is paused or has handed the lights back to the Nanoleaf app (see [Hands-off after a Nanoleaf app change](#hands-off-after-a-nanoleaf-app-change)).
- **Token**: the password-like key that lets Leafstream send commands to the controller. See [Get a Nanoleaf token](#get-a-nanoleaf-token).

## What Leafstream does

Leafstream runs inside Home Assistant, between WLED and the Nanoleaf controller:

1. WLED runs an effect and sends each frame over [DDP](https://kno.wled.ge/interfaces/ddp/) to Home Assistant. WLED runs on a bare ESP32 set up with the [WLED web installer](https://install.wled.me), with no LEDs attached.
2. Leafstream receives each frame, converts it into Nanoleaf's streaming format and sends it to the Nanoleaf controller, one WLED LED per puck.
3. The Nanoleaf controller shows the colors on the pucks.

You pick effects, segments and presets in WLED or the Home Assistant WLED integration. Leafstream adds no effects of its own. It carries the frames, starts streaming on the controller when they arrive, and stops when WLED goes quiet or Leafstream is paused, so the Nanoleaf app and the core Nanoleaf integration can control the lights again.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/funkadelic/ha-leafstream/main/docs/images/architecture-dark.svg">
  <img src="https://raw.githubusercontent.com/funkadelic/ha-leafstream/main/docs/images/architecture-light.svg" alt="WLED on an ESP32 sends DDP frames over UDP port 4048 to Leafstream in Home Assistant, which streams them to the Nanoleaf controller over UDP port 60222 and uses HTTP port 16021 for setup and status checks">
</picture>

## Supported Nanoleaf devices

Add one Leafstream entry per Nanoleaf controller. All entries share one listener on UDP port 4048, the only port WLED sends DDP to. Each entry plays its own range of the WLED frame, starting at its LED offset, so one WLED can drive several controllers as one long string (see [More than one controller](#more-than-one-controller)). Running two controllers is tested in CI only, not on real hardware.

Leafstream is verified on [Nanoleaf Permanent Outdoor Lights](https://nanoleaf.me/en-us/collections/nanoleaf-exterior-lighting), model NL73K3, firmware 5.2.59.

These other Nanoleaf Essentials models are untested. Nanoleaf documents the same local API for them as for the verified model, so Leafstream drives them the same way, one WLED LED per light. Setup accepts them and shows a notice in **Settings > Repairs** that links to a short form for reporting how the model works. A model Leafstream does not recognize is also accepted, with a similar notice.

| Product | Model |
| --- | --- |
| Holiday String Lights (2023) | NL71K1 |
| Holiday String Lights (2024) | NL71K2 |
| Indoor HD Lightstrip | NL72K1 |
| Indoor Lightstrip | NL72K3 |
| Floor Lamp | NL72K4 |
| Rope Lights | NL72K6 |
| Outdoor String Lights | NL73K1 |
| WiFi A19 bulb | NL75K1 |

These devices need controller firmware newer than 3.0.10. Update the controller in the Nanoleaf app before setting up Leafstream.

Nanoleaf panel products are refused at setup. These are Light Panels, Shapes, Canvas, Elements and Lines. So is any controller with model number NL22, NL29, NL42, NL45, NL47, NL48, NL52, NL55, NL59 or NL69, or that reports a panel layout. Panels use the same streaming protocol, but each panel is addressed by its own ID from the panel layout, not by its position along a string, and Leafstream does not map WLED LEDs to panel IDs at this time.

Leafstream drives only the color (RGB) LEDs in each puck. Nanoleaf's streaming API has no way to drive the pucks' separate warm white and cool white LEDs, so effects show white by mixing red, green and blue. For true white light, use the Nanoleaf app or the built-in Nanoleaf integration while Leafstream is paused or WLED is idle.

Leafstream needs the controller's Wi-Fi API, so Thread-only or Bluetooth-only Essentials devices cannot be used.

## Install

Leafstream needs Home Assistant 2026.9.0 or newer. The easiest way to add it is the **Open your Home Assistant instance** button at the top of this page. It opens Leafstream in the Marketplace, or in HACS before Home Assistant 2026.11. Select **Install** (**Download** in HACS), then continue with [Set up](#set-up). The Marketplace usually opens setup right away and asks for a restart only if one is needed; HACS needs a restart first.

To add Leafstream by hand instead:

1. On Home Assistant 2026.11 and later, go to **Settings > Marketplace**, select **Add from link**, enter `https://github.com/funkadelic/ha-leafstream` and select **Add**. Adding a repository this way needs a GitHub account; if GitHub is not connected yet, the Marketplace asks you to connect it. Open **Leafstream** and select **Install**.
2. On older versions, HACS must already be installed (see [hacs.xyz](https://hacs.xyz)). In HACS, open the three-dot menu and choose **Custom repositories**. Enter the same link, pick the type **Integration** and select **Add**. Search HACS for **Leafstream**, select **Download** and restart Home Assistant.
3. Continue with [Set up](#set-up).

## Set up

1. Go to **Settings > Devices & services > Add integration > Leafstream**.
2. Enter the Nanoleaf controller's IP address or hostname. If you use an IP address, give the controller a fixed address first (a DHCP reservation in your router), so it keeps the same address after a restart.
3. Pick the token. When the built-in Nanoleaf integration (the one that ships with Home Assistant) is already set up for this controller with the same IP address or hostname you entered in step 2, choose **Use the Nanoleaf integration's token**. Otherwise choose **Enter a token** and paste an API token for the controller (see [Get a Nanoleaf token](#get-a-nanoleaf-token)).
4. Set **Maximum frames per second** (default 45, from 1 to 60). Leafstream listens for WLED's frames on UDP port 4048, the only port WLED's DDP output sends to. Setup stops with an error if another program on the Home Assistant host already uses that port. When another Leafstream entry already exists, this step also asks for **LED offset**, filled in with the LED counts of the controllers already added (see [More than one controller](#more-than-one-controller)).

### Get a Nanoleaf token

A token is a password-like key the controller issues once you put it in pairing mode.

The simplest way is to add the core [Nanoleaf integration](https://www.home-assistant.io/integrations/nanoleaf/) for the same controller first. Its setup asks you to put the controller in pairing mode. Do that from the Nanoleaf app: open the controller's device settings, turn on **Enable API**, tap **Connect to API**, then select **Submit** in Home Assistant within 30 seconds. Leafstream then offers that token during its own setup.

To get a token without the core integration, put the controller in pairing mode the same way (the iOS app hides **Connect to API** until **Enable API** is turned on), then within 30 seconds run this from a terminal on any computer on the same network:

```sh
curl -X POST http://<controller-ip>:16021/api/v1/new
```

The reply holds the token as `{"auth_token": "..."}`.

## WLED setup

1. Connect WLED to your Wi-Fi network.
2. Go to **Config > WiFi & Network > WiFi Power** and check **Disable WiFi sleep**.
3. Go to **Config > LED & Hardware** and under **LED outputs** add an output of type **DDP RGB (Network)** and set its **Length** to the number of pucks on your strings (30 in the screenshot below). Leafstream does not accept the RGBW type.
4. For **IP address**, enter the IP address of your Home Assistant instance running Leafstream.

<picture><img src="https://raw.githubusercontent.com/funkadelic/ha-leafstream/main/docs/images/wled-ddp-output.png" alt="WLED LED outputs settings with a DDP RGB (network) output, length 30, sending to IP address 192.168.1.228"></picture>

> [!NOTE]
> If you put smart-home devices on a separate network or VLAN, or run a firewall on the Home Assistant host, allow UDP port 4048 from WLED to Home Assistant.

Run an effect in WLED. The Nanoleaf lights follow it, and the **Streaming** sensor turns on once frames arrive. If the lights stay dark, check the **WLED** sensor: it reads **Connected** whenever Leafstream accepts frames from WLED, even while it is paused. If it stays **Disconnected**, recheck the steps above. If the **WLED source IP** option is set, correct it or clear it, since frames from any other address are ignored.

After you add or remove strings, turn the Nanoleaf controller off and on again (unplug it or switch off its power). The controller counts its LEDs only when it starts up, so until then it keeps reporting the old count. Then set WLED's LED count to match, or with more than one controller, the total of all their counts. When WLED's count does not match (with more than one controller, when it falls short of a controller's range), Leafstream re-reads the controller's count once each time WLED starts sending and reloads itself if it changed. It checks again after WLED goes idle, or you can reload the integration. The **LED count** sensor shows the count in use.

### More than one controller

One WLED can drive several Nanoleaf controllers as one long string. WLED sends all of its LEDs in every frame, and each Leafstream entry plays its own range of them: the entry's **LED offset** is the first WLED LED it plays, and the controller's LED count sets how many.

1. Add a Leafstream entry for each controller (see [Set up](#set-up)). From the second one on, setup fills in **LED offset** with the LED counts of the controllers already added, so each new controller's range starts where the earlier ones end.
2. In WLED, set the **Length** of the DDP RGB (Network) output to the total of all the controllers' LED counts. Two controllers with 10 pucks each need a length of 20.
3. Under **Segments**, add one segment per controller. Set its **Start LED** to the entry's LED offset and its **Stop LED** to the offset plus the controller's LED count: 0 and 10 for the first controller, 10 and 20 for the second. WLED leaves the Stop LED itself out of the segment. Each segment runs its own effect; for one effect across every controller, use a single segment that covers all the LEDs.
4. To move a controller's range later, change its **LED offset** under [Options](#options). The **LED offset** and **LED count** sensors show each controller's range.

Leafstream never changes an offset by itself. After you add or remove pucks on one controller, update the LED offset of each controller after it and WLED's length to match. If ranges overlap or leave a gap, see [Repairs](#repairs).

If each controller has its own WLED instead, set each entry's **WLED source IP** to its WLED's address and its **LED offset** to 0 under [Options](#options).

## Network security

Leafstream accepts DDP on all of the Home Assistant host's network connections (IPv4). DDP has no authentication, so any device on your network can send frames to the lights. To accept frames only from WLED, set **WLED source IP** under [Options](#options) and limit UDP port 4048 to WLED in your firewall.

The Nanoleaf local API uses plain HTTP. The token goes across your network unencrypted with each request, so keep the controller on a network you trust.

## Options

Open the integration's **Configure** screen to change:

- **Maximum frames per second**: upper limit on frames sent to the controller each second, from 1 to 60.
- **WLED source IP**: only frames from this address are accepted. It stops stray senders, but another device on the same network can pretend to have WLED's address, so keep the firewall rule.
- **Transition**: how long the lights fade between frames, in tenths of a second, from 0 to 20.
- **LED offset**: the first WLED LED this controller plays, counting from 0. Leave it at 0 when WLED drives only this controller. With more than one, see [More than one controller](#more-than-one-controller).

Leafstream sends colors as WLED outputs them, so set gamma in WLED with **Use Gamma correction for color** under **LED Preferences**, which is on by default.

Saving a change reloads the integration.

The controller's own brightness, set in the Nanoleaf app or the built-in Nanoleaf integration, also scales Leafstream's output. Use WLED's brightness for effects and leave the controller at full.

## Entities

The Leafstream device page shows the controller's serial number, firmware version and hardware version, read each time the integration loads.

- **Paused** (switch): while on, WLED frames are held and the controller is left alone. Turn it off to resume streaming.
- **Streaming** (binary sensor): on while Leafstream is sending frames to the controller.
- **WLED** (diagnostic binary sensor): **Connected** while frames arrive from WLED, even while Leafstream is paused or has handed the lights back to the Nanoleaf app. It changes to **Disconnected** about 3 seconds after WLED goes quiet.
- **Frames per second** and **Errors** (diagnostic sensors): frames sent to the controller in the last second, and a running count of faults. Frames per second is disabled by default on a new install: to turn it on, open the sensor from the device page and switch on **Enabled** in its settings. An install that already had it keeps its setting. Errors counts messages from WLED that Leafstream could not read, network errors, and failed attempts to start streaming on the controller. Packets from a source other than the configured WLED IP are not counted. The count starts again at zero when the integration reloads. With more than one controller, network errors on the shared WLED port count on every controller's Errors sensor, and that part of the count resets only when Home Assistant restarts or every Leafstream entry is unloaded.
- **LED count** (diagnostic sensor): the number of LEDs the controller reported when the integration loaded.
- **LED offset** (diagnostic sensor): the first WLED LED this controller plays, set under [Options](#options).

## Automation examples

To add one, go to **Settings > Automations & scenes**, select **Create automation**, then **Create new automation**, open the three-dot menu, select **Edit in YAML** and paste the example. Replace each example entity ID with the real one from **Settings > Devices & services > Entities**: Home Assistant keeps an entity ID when you rename a device, and you can change it yourself.

**Run an evening WLED preset at sunset.** This resumes streaming and picks a preset.

```yaml
alias: Nanoleaf effects at sunset
triggers:
  - trigger: sun
    event: sunset
actions:
  - action: switch.turn_off
    target:
      entity_id: switch.nanoleaf_lights_paused
  - action: select.select_option
    target:
      entity_id: select.wled_preset
    data:
      option: Evening
```

The Preset select comes from the Home Assistant WLED integration. Replace `select.wled_preset` with your WLED device's Preset entity ID and `Evening` with one of your own preset names.

**Get a message when the controller loses power or Wi-Fi.** **Streaming** goes unavailable when the controller stops answering, and this notifies you once it has been unavailable for 5 minutes.

```yaml
alias: Nanoleaf controller offline
triggers:
  - trigger: state
    entity_id: binary_sensor.nanoleaf_lights_streaming
    to: "unavailable"
    for:
      minutes: 5
actions:
  - action: persistent_notification.create
    data:
      title: Leafstream
      message: The Nanoleaf controller is not answering.
```

**Stop streaming at 23:00 and leave the lights as they are.** Turning **Paused** on stops streaming.

```yaml
alias: Hold Leafstream overnight
triggers:
  - trigger: time
    at: "23:00:00"
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.nanoleaf_lights_paused
```

The first example turns **Paused** off again at sunset. While **Paused** is on, nothing restarts streaming (see [With the core Nanoleaf integration](#with-the-core-nanoleaf-integration)).

## When the controller is unreachable

When the controller stops answering, **Streaming** and **Frames per second** (when enabled) go unavailable after a few missed checks: about 15 to 20 seconds while streaming, up to about 2 minutes while idle. Leafstream logs one line when the controller drops and one when it returns. **Paused**, **Errors** and **WLED** stay available the whole time, and streaming resumes on its own once the controller is back.

## Hands-off after a Nanoleaf app change

After a scene, a solid color or lights off from the Nanoleaf app, Leafstream usually leaves the lights alone until WLED has been quiet for about 3 seconds or Paused is toggled. If the controller missed a status check just before the change, Leafstream treats it as a restart and resumes streaming over the app's choice while WLED keeps sending.

## With the core Nanoleaf integration

Leafstream does not depend on the core Nanoleaf integration. Both can stay installed for the same controller, and setup can reuse the core integration's token (see [Get a Nanoleaf token](#get-a-nanoleaf-token)).

While WLED sends and **Paused** is off, Leafstream drives the lights. When WLED has been quiet for about 3 seconds, Leafstream stops sending and stops restarting streaming, so the core integration and the Nanoleaf app control the lights with nothing in the way. Picking a scene, a color or lights off there while WLED runs usually hands the lights back too; see [Hands-off after a Nanoleaf app change](#hands-off-after-a-nanoleaf-app-change).

Turning **Paused** on stops streaming and leaves the lights as they are. Nothing is restored, and nothing restarts streaming until **Paused** is turned off, disabled or deleted. The Paused setting survives a Home Assistant restart.

## Token problems

When the controller rejects the stored token, Home Assistant lists a reauthentication issue in **Settings > Repairs**, and its form asks for a new token.

To change the host or token without losing the device, open the integration's menu and choose **Reconfigure**. Leave the token empty to keep the current one.

## Repairs

If no frame has arrived from WLED 15 minutes after Leafstream loads, **Settings > Repairs** lists a **No frames from WLED** warning with a link to [WLED setup](#wled-setup). With a WLED source IP set, the warning also tells you to check that WLED sends from that address. The first frame clears it. Reloading the integration starts the 15 minutes again.

Repairs lists **Leafstream LED ranges overlap or leave a gap** when two or more entries play the same WLED LEDs, or when no entry plays some of the LEDs between their ranges. Only entries with the same **WLED source IP**, or with none set, are compared. The warning names each controller and its range.

To fix it, change a controller's **LED offset** under [Options](#options) so each range starts one LED after the one before it ends. The warning clears once the entry has reloaded, which needs its controller online. Disabled entries keep their range, so if you replaced a controller, delete its old entry. If controllers mirror each other on purpose, ignore the warning: it stays hidden until a range changes. Unused LEDs before the first controller's offset are fine.

If WLED's frames stay shorter than a controller's LED offset plus its LED count for about a minute, Repairs lists **WLED frames are too short for** that controller, or **WLED frames end before** its LEDs when they reach none of them. The lights past the end of the frame stay dark. Set the **Length** of WLED's DDP RGB (Network) output to at least the offset plus the count, or check the LED offset. The warning clears on the first long enough frame. If the short frames are on purpose, ignore the warning: it stays hidden until a long enough frame arrives.

## Diagnostics

To download diagnostics, open the integration under **Settings > Devices & services**, then choose **Download diagnostics** from the integration's menu. The file leaves out the token, the controller's host, the WLED source IP and the controller's serial. It keeps the settings, state flags, counters and the LED count of WLED's last frame, so you can attach it to an issue.

## Remove

1. In **Settings > Devices & services**, open Leafstream and choose **Delete** from each entry's menu. This stops streaming, removes the devices and their entities, and frees UDP port 4048 once the last entry is gone. It leaves the core Nanoleaf integration untouched.
2. Uninstall it from **Settings > Marketplace**: open Leafstream, then choose **Uninstall** from its three-dot menu. On older versions, open Leafstream in HACS, choose **Remove** from its menu and restart Home Assistant.
3. In WLED, delete the DDP RGB (Network) output or point it elsewhere. Remove the UDP firewall rule if nothing else uses it.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup, checks and mutation testing.
