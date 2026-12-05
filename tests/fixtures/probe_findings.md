# Controller probe findings

Answers from one hardware session against a Nanoleaf Permanent Outdoor Lights controller, backed by the redacted capture in `probe_capture.json`. Each section is marked answered or open.

Setup: WLED 16.0.1 with a "DDP RGB (network)" output (length 10, port 4048) aimed at the Home Assistant host. A router rule lets only the WLED ESP32 reach Home Assistant on UDP 4048.

## Controller identity (answered)

`GET /` returns model `NL73K3`, firmware 5.2.59, hardware 1.2.0. `serialNo` is present (the capture holds a placeholder, never the real value), so a serial is available for a unique ID.

## LED count (answered, with an anomaly open)

One string of 10 pucks is connected, so `GET /length` should say `numLEDs: 10`. It did in the morning runs and after a power cycle. For about 20 minutes in the afternoon it said 90, with no hardware change. The committed capture's display and off steps ran in that window and record 90. Open: do not trust a single `/length` read at setup. Re-read it, and treat a changed value as something recovery has to handle.

## Wrong token on GET / (answered)

`GET /` with a deliberately wrong token returned 401. A reload after a rejected display PUT therefore ends in the auth-failed state and cannot loop.

## Display PUT (answered)

`PUT /effects` with the extControl v2 display command returned 204 with an empty body. Every puck showed solid red while frames streamed.

## effects/select around streaming (answered, signal not proven)

Before streaming it was a scene name in the author's observation. In the committed capture the pre-PUT read was already `{"select": ""}`. After and during streaming it reads `{"select": ""}`. An empty value is a candidate streaming-active signal, but the capture alone cannot separate "streaming" from "nothing selected". Open: confirm over more runs before relying on it.

## Lights turned off (answered)

With the lights turned off through `PUT /state`, the display PUT plus UDP frames lit them up red. Streaming frames switch the lights back on, so the integration does not need to power them on first.

## Scene pick (answered)

After picking a scene in the Nanoleaf app, `effects/select` shows the scene name and `GET /` reports `colorMode: effect`.

## Reboot (answered)

The controller was unreachable for 12.6 s after a power cycle. Afterwards `effects/select` showed the previously saved scene, so streaming mode is dropped and the integration has to enable it again. A scene pick and a reboot both end with a scene name selected, so `effects/select` alone probably cannot tell them apart. Open.

An earlier reboot attempt tripped the GFCI and the controller stayed off past the 180 s limit. That run is not in the capture.

## Chunking (answered)

With 10 LEDs, `--chunk 20` is a single datagram per frame. `--chunk 3` (4 datagrams per frame) changed every puck. The controller applies a frame split across several datagrams.

## Per-puck placement (answered)

`--led 0` lit the puck nearest the controller and `--led 9` lit the last puck: one index per puck. Through WLED, a 1-LED segment at LED 0 in red lit only the first puck.

## End to end (pace open)

WLED Rainbow through the integration played per-puck and moved across the pucks. Reloading the entry while the effect ran brought it back almost immediately. Open: pace against WLED's own preview was not measured.
