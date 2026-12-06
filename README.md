<!-- markdownlint-disable MD013 -->
# ha-leafstream

Home Assistant integration that streams WLED effects to Nanoleaf Essentials lights, with per-puck control

## What it does

A WLED instance on an ESP32 with no LEDs attached sends its output over DDP to Home Assistant. leafstream turns each frame into Nanoleaf's streaming format and drives every puck on the controller, so WLED effects, segments and presets play on the Nanoleaf lights. WLED stays the control surface; leafstream only carries the frames.

## Set up

1. Go to **Settings > Devices & services > Add integration > Leafstream**.
2. Enter the controller's IP address or hostname.
3. Pick the token. When the core Nanoleaf integration already manages this controller, choose **Use the Nanoleaf integration's token**. Otherwise choose **Enter a token** and paste an API token for the controller.
4. Set the **DDP port** (default 4048) and **Maximum frames per second** (default 45, from 1 to 60). A port another program already holds is refused.

## WLED setup

1. In WLED, add an LED output of type **DDP RGB (Network)**.
2. Point it at Home Assistant's IP address and the DDP port from setup.
3. Set its LED count to the number of pucks on the Nanoleaf controller.
4. Allow UDP on the DDP port (4048 by default) from WLED to Home Assistant in any firewall between them.

Run an effect in WLED. The Nanoleaf lights follow it.

## Options

Open the integration's **Configure** screen to change:

- **Maximum frames per second**: upper limit on frames sent to the controller each second, from 1 to 60.
- **DDP port**: the UDP port WLED sends to. A port another program holds is refused.
- **WLED source IP**: only frames from this address are accepted. This stops stray senders but is not authentication, since another host on the same network can spoof the address, so keep the firewall rule.
- **Gamma**: color correction from 1.0 to 3.0. 1.0 leaves colors unchanged; leave it at 1.0 if WLED already applies gamma.
- **Transition**: how long the lights fade between frames, in tenths of a second, from 0 to 20.

Saving a change reloads the integration.

## Entities

- **Paused** (switch): while on, WLED frames are held and the controller is left alone. Turn it off to resume streaming.

## Hands-off after a Nanoleaf app change

After a scene, a solid color or lights off from the Nanoleaf app, leafstream usually leaves the lights alone until WLED has been quiet for about 3 seconds or Paused is toggled. If the controller missed a status check just before the change, leafstream treats it as a restart and resumes streaming over the app's choice while WLED keeps sending.

## Token problems

When the controller rejects the stored token, Home Assistant lists a reauthentication issue in **Settings > Repairs**, and its form asks for a new token.

To change the host or token without losing the device, open the integration's menu and choose **Reconfigure**. Leave the token empty to keep the current one.
