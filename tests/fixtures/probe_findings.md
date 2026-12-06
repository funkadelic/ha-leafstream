# Controller probe findings

Answers from one hardware session against a Nanoleaf Permanent Outdoor Lights controller, backed by the redacted capture in `probe_capture.json`. Each section is marked answered or open.

Setup: WLED 16.0.1 with a "DDP RGB (network)" output (length 10, port 4048) aimed at the Home Assistant host. A router rule lets only the WLED ESP32 reach Home Assistant on UDP 4048.

## Controller identity (answered)

`GET /` returns model `NL73K3`, firmware 5.2.59, hardware 1.2.0. `serialNo` is present (the capture holds a placeholder, never the real value), so a serial is available for a unique ID.

## LED count (answered, with an anomaly open)

One string of 10 pucks is connected, so `GET /length` should say `numLEDs: 10`. It did in the morning runs and after a power cycle. For about 20 minutes in the afternoon it said 90, with no hardware change. The committed capture's display and off steps ran in that window and record 90. Open: do not trust a single `/length` read at setup. Re-read it, and treat a changed value as something recovery has to handle.

A second episode followed before the streaming session. Setup logged that WLED sends 10 LEDs but the controller has 90. Three direct reads two seconds apart all returned 90, reloading the entry did not clear it, and a controller power cycle did (three reads of 10). Answered: re-reading `/length` does not recover from this state, and only a power cycle cleared it. The cause is still unknown.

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

## End to end (answered)

WLED Rainbow through the integration played per-puck and moved across the pucks. Reloading the entry while the effect ran brought it back almost immediately. Pace was settled later at 45 fps on the live install: see Live confirmation.

## Session setup (answered)

The probe ran inside the Home Assistant container on the wired Home Assistant host, which uses host networking, with the Leafstream entry disabled. The controller is on a different subnet than Home Assistant, routed. `tcpdump` on the host showed `tos 0xa0` on all five captured frames to UDP 60222, so the mark leaves the host. A routed hop sits between the host and the controller, so this does not show the mark survives to the access point; the load test below is the real check.

Load for the DSCP and transition runs: 4K YouTube streaming at 4K on an iPhone on the same access point. Access point model: "AP-Lite Garage" (the author's name for it). The capture's free-text answer for the download is blank, so this is from the author's session notes.

## FPS ramp (answered)

A walking puck streamed for 10 s at each level, one question per level: stutter or missing pucks. Every level was clean.

- 10 fps: 100 frames, no stutter.
- 20 fps: 200 frames, no stutter.
- 30 fps: 300 frames, no stutter.
- 40 fps: 400 frames, no stutter.
- 60 fps: 600 frames, no stutter.

Sender lag was 0 ms and no frame went out late at any level. The highest tested level, 60, was clean, so the ceiling is set at 60 and the default is floor(0.75 x 60) = 45. No rate above 60 was tested, so 60 is a cap, not a measured limit.

The walker moves one puck every 0.3 s, so a run is many identical frames. It cannot show frames the controller skips silently. The default of 45 follows the rule, so a fast WLED effect was checked live at 45 (answered): it looked smooth with no missing pucks, so the default stays. See Live confirmation.

## Datagram size (answered: no size limit measured)

The step streamed the same walker with each frame padded to 150, 183, 184 and 300 records. Each record is 8 bytes after a 2-byte count, so 150 records is 1202 bytes, 183 is 1466 (the largest that fits a 1500-byte MTU with IP and UDP headers), 184 is 1474 (fragments) and 300 is 2402. All four sizes left every puck dark.

That is not a size limit. The controller drops a frame that carries more records than it has LEDs, or that repeats a puck ID, and the padding does exactly that. The 150 run was dark too, so the padded frames are dropped at every size. Production frames are never padded, so this step cannot measure fragmentation on a 10-puck string.

Decision: LEDs per datagram stays at 150, carried over unmeasured. The floor(0.8 x largest clean size) rule has no clean size to work from. A string of more than 10 pucks is needed to test the split.

## Delta frames (answered)

All pucks were set red, then a frame carried only LED 0 in blue. LED 0 turned blue and the other nine stayed red, so LEDs left out of a frame hold their last color.

## Silence (answered)

The walker ran for 2 s, all pucks went solid green, then nothing was sent for 1, 2, 5, 10 or 30 s, then a full red frame was sent with no new display PUT. Each gap ran twice: once with `GET /effects/select` and `GET /` polled about every 0.5 s through the gap, and once unpolled.

At every gap and in both arms the pucks held green through the silence and turned red when frames resumed. Frames therefore applied after 30 s of silence without a new display PUT, polled or not.

In the polled arm `effects/select` read empty on all 115 polls, and `colorMode` read `effect` on all of them. It never changed during or after a gap.

The keyframe interval stays at 1.0 s as a design choice. This step sent no frames during the gap and a full frame after it, so it shows the controller holds a frame and takes a full frame after up to 30 s of silence; it does not measure how often a full frame is needed.

## Streaming-active signal (answered)

`effects/select` and `colorMode` from `GET /`, three select reads per state:

| State | select | colorMode |
|-------|--------|-----------|
| Solid color, lights on, no scene, no stream | empty | `hs` |
| A scene picked | scene name | `effect` |
| Lights off (scene still selected) | scene name | `effect` |
| Streaming | empty | `effect` |

An empty `select` shows up while nothing is streaming (solid color), so empty alone does not confirm streaming. Among these four states, an empty `select` together with `colorMode: effect` appeared only while streaming. This was one session.

## On-state shape (answered)

`GET /state/on` returns `{"on": {"value": true}}`, wrapped in an `on` key, not a bare `{"value": true}`. The `on` key matches the shape inside `GET /state`.

## Lights off mid-stream (answered)

The probe sent the off PUT while frames streamed, then read `GET /state/on` and `GET /effects/select` once a second. The first read, taken about 60 ms after the PUT returned, said on. The next seven said off. `select` stayed empty throughout. The pucks went dark and stayed dark through 675 frames, so frames did not relight them.

The verdict row below overrides the plain rule (any read of true gives "reads true"). The one true read came 60 ms after the PUT, before the controller's state caught up; the lights were already dark and every later read said off. A lights-off check should wait about a second, or require two off reads in a row, before it acts.

## Poll disturbance (answered)

Four blind 20 s runs, polling every 5 s in two of them (order: polled, unpolled, polled, unpolled). All four scored 0 for stutter, so the mean was 0.0 polled and 0.0 unpolled. Polling every 5 s does not disturb the stream.

## WLED idle and off (answered)

With a static effect WLED kept sending at 65.6 packets per second. After WLED was turned off the last packet arrived 0.7 s later. WLED keeps sending under a static effect and goes quiet within about a second of off, so the 3.0 s idle timeout stands.

## DSCP (answered)

The wire check passed: `tcpdump` showed `tos 0xa0` leaving the host. Four blind 20 s runs under the 4K video load, in the order plain, marked, plain, marked, each scored 0 (smooth) to 3 (freezes or dropouts) before the order was revealed. All four scored 0, so the marked mean (0.0) is not at least 1 point below the plain mean (0.0), and the mark is dropped.

The keep rule (blind 0 to 3 stutter scores, keep only when the marked arm is at least 1 point lower) was a judgment rule fixed before the session, not a measured limit.

## Transition (answered)

Six 10 s runs under the same load: the fast walker, then a slow color fade, each at transition values 0, 1 and 2 in hidden order (walker order 0, 1, 2; fade order 0, 2, 1). Every run scored 0 for stutter and 0 for smear. No value beat 0, so the default is 0.

The rule (a higher value is chosen only when it scores at least 1 point less stutter than 0 without more smear on the fast effect, the lower value winning a tie) was a judgment rule fixed before the session, not a measured limit.

## Chosen defaults and verdicts

| Setting | Value |
|---------|-------|
| Max FPS default | 45 |
| Max FPS ceiling | 60 |
| LEDs per datagram | 150 |
| Keyframe interval | 1.0 s |
| Idle timeout | 3.0 s |
| Poll interval | 5.0 s |
| Transition default | 0 |
| DSCP CS5 | drop |
| Delta frames | omitted LEDs hold |
| WLED static effect | keeps sending |
| Streaming signal | empty also when not streaming |
| state/on shape | differs |
| Lights off mid-stream | state/on reads false |
| 5 s poll | no disturbance |

## Live confirmation (answered)

Setup: the branch build ran on the author's Home Assistant OS install, and the Leafstream entry was re-added at max FPS 45 so it stored the measured defaults. WLED 16.0.1 was checked through its config before the run: Wi-Fi sleep off and target refresh rate 45 FPS, matching the max FPS. The effect was "Rainbow". Every check below was observed by the author on the lights and answered yes.

- (a) answered: Rainbow played per puck at 45 fps, smooth, with no missing pucks.
- (b) answered: after a controller power cycle with Rainbow running, the effect came back on its own about 5 s after the controller was reachable again.
- (c) answered: a scene picked in the Nanoleaf app stayed in place while WLED kept sending.
- (d) answered: turning WLED off, waiting 5 s and turning it on took the lights back.
- (e) answered: with WLED off, the core Nanoleaf light entity changed the lights with nothing fighting it.
- (f) answered: with Paused on, the lights froze as they were, and the core Nanoleaf entity controlled them while paused.
- (g) answered: after a Home Assistant restart, Paused was still on and the lights were left as last set.
- (h) answered: turning Paused off brought Rainbow back.
- (i) answered: lights switched off in the Nanoleaf app stayed off, and turning WLED off then on after 5 s brought Rainbow back.
- (j) answered: with the controller unplugged and WLED sending, the display PUT retries came about 7, 12, 22 and 40 s apart. That is the 5, 10, 20 and 40 s backoff plus about 2 s for each failed request. The effect returned about 12 s after power was restored. The 60 s cap was not reached because the controller came back during the 40 s wait. The first failure logs as a warning and later repeats at debug level.
- (k) answered: a solid color set from the Nanoleaf app stayed in place, because the bridge yields on the controller's color mode. Turning WLED off then on brought Rainbow back.

The fast-effect check at 45 fps (a) settles the open pace item and the fps caveat above.
