# Changelog

## [0.7.1](https://github.com/funkadelic/ha-leafstream/compare/v0.7.0...v0.7.1) (2027-01-01)


### Other Changes

* bump amannn/action-semantic-pull-request ([#74](https://github.com/funkadelic/ha-leafstream/issues/74)) ([749e80b](https://github.com/funkadelic/ha-leafstream/commit/749e80ba32cbf3926a0311a737f9709538c38426))

## [0.7.0](https://github.com/funkadelic/ha-leafstream/compare/v0.6.1...v0.7.0) (2026-12-29)


### What's new

* You no longer need a terminal or the core Nanoleaf integration to get a token. During setup, choose **Pair with the Nanoleaf controller**, tap **Connect to API** in the Nanoleaf app, then select **Submit**. You can still paste a token.
* If the Nanoleaf controller rejects the token later, you can pair again from **Settings > Repairs**.
* The **Use the Nanoleaf integration's token** option is gone. As @frenck pointed out in the review of our HACS submission, a custom integration should not read another integration's stored credentials, even when the user picks it from a menu. Existing setups keep working and don't need to pair again.


### Added

* pair with the Nanoleaf controller instead of reusing the core integration's token ([#73](https://github.com/funkadelic/ha-leafstream/issues/73)) ([ddf3032](https://github.com/funkadelic/ha-leafstream/commit/ddf3032fa20fb416b1324829f7833294f4a21800))


### Other Changes

* bump actions/create-github-app-token from 3.4.0 to 3.5.0 ([#71](https://github.com/funkadelic/ha-leafstream/issues/71)) ([64d5bb7](https://github.com/funkadelic/ha-leafstream/commit/64d5bb7e4d143c936c6139653e305627b7fdd2ce))
* bump googleapis/release-please-action ([#69](https://github.com/funkadelic/ha-leafstream/issues/69)) ([8e7ef1f](https://github.com/funkadelic/ha-leafstream/commit/8e7ef1ff90da228f0e01c36f67f13b5c4c061ea8))
* bump mypy from 2.4.1 to 2.5.0 in the pip group across 1 directory ([#70](https://github.com/funkadelic/ha-leafstream/issues/70)) ([404fa1c](https://github.com/funkadelic/ha-leafstream/commit/404fa1cf2126fcde8854403119233a84e4ce8388))
* bump SonarSource/sonarqube-scan-action from 8.5.1 to 9.0.0 ([#72](https://github.com/funkadelic/ha-leafstream/issues/72)) ([2e2c94e](https://github.com/funkadelic/ha-leafstream/commit/2e2c94eb3e384e7607b88f1e5b3895c638714754))
* bump the pip-patch group with 2 updates ([#63](https://github.com/funkadelic/ha-leafstream/issues/63)) ([7ef5924](https://github.com/funkadelic/ha-leafstream/commit/7ef592452ec32920430ec1fd890e71ec8d00de8f))
* bump the pip-patch group with 2 updates ([#68](https://github.com/funkadelic/ha-leafstream/issues/68)) ([15ce690](https://github.com/funkadelic/ha-leafstream/commit/15ce690ac6be66db5511611d9e24b3cb27933575))
* get mutmut running again ([#62](https://github.com/funkadelic/ha-leafstream/issues/62)) ([e6c80fe](https://github.com/funkadelic/ha-leafstream/commit/e6c80fea238486bcbe413a644df453bb8b63159c))
* pin bluetooth test dependencies ([#66](https://github.com/funkadelic/ha-leafstream/issues/66)) ([2a9c21d](https://github.com/funkadelic/ha-leafstream/commit/2a9c21d47e9ad46dd0cc6ab927cd27fb7d409867))
* set the Snyk Python version to 3.14 ([#67](https://github.com/funkadelic/ha-leafstream/issues/67)) ([b566d0f](https://github.com/funkadelic/ha-leafstream/commit/b566d0ff92010bf3bdbc31a942e7736e3212dbc5))
* split composite assertions ([#65](https://github.com/funkadelic/ha-leafstream/issues/65)) ([8d616c3](https://github.com/funkadelic/ha-leafstream/commit/8d616c38c6ec2acf3937261077bb3a45c5ce454b))

## [0.6.1](https://github.com/funkadelic/ha-leafstream/compare/v0.6.0...v0.6.1) (2026-12-17)


### What's new

* If the Nanoleaf controller goes offline while WLED is idle, Home Assistant shows it after about a minute and a half, down from about 2 minutes.
* If you add lights and the Nanoleaf controller doesn't answer when Leafstream re-reads its LED count, Leafstream tries again after 30 seconds. It used to retry on the next WLED frame, so a Nanoleaf controller that was still starting up got repeated requests.
* With more than one Nanoleaf controller, an error handling WLED's data for one of them no longer adds to the **Errors** sensor of the others.
* The device page shows the model the Nanoleaf controller reports now. It used to keep the one saved during setup.


### Fixed

* count listener errors per controller and show the current model ([#60](https://github.com/funkadelic/ha-leafstream/issues/60)) ([105ec8d](https://github.com/funkadelic/ha-leafstream/commit/105ec8de88bd7e61f8e3b995afaa7237567427b5))
* retry a failed LED count check after 30 seconds ([#59](https://github.com/funkadelic/ha-leafstream/issues/59)) ([7856579](https://github.com/funkadelic/ha-leafstream/commit/7856579f431540ba641e61f12d2a3856a9a2c5f7))


### Changed

* simplify how background checks are scheduled and stopped ([#61](https://github.com/funkadelic/ha-leafstream/issues/61)) ([4e039cf](https://github.com/funkadelic/ha-leafstream/commit/4e039cf01f96c4c8f30df54dffa96e36e05402f5))


### Other Changes

* add a demo clip to the README ([#57](https://github.com/funkadelic/ha-leafstream/issues/57)) ([48c3eac](https://github.com/funkadelic/ha-leafstream/commit/48c3eace3608dd539c7d59874aaaf46e27173fd2))

## [0.6.0](https://github.com/funkadelic/ha-leafstream/compare/v0.5.1...v0.6.0) (2026-12-15)


### What's new

* You can now add more than one Nanoleaf controller. Add a Leafstream entry for each, and one WLED can run an effect across all of them as one long string, or a different effect on each. To set it up, follow **More than one controller** in the README. This hasn't been tested with two real controllers yet, so please open an issue to say how it works for you.
* Each controller has a new **LED offset** setting under **Configure**: the first WLED LED it plays. Setup fills it in when you add another controller. If you have one controller, leave it at 0.
* **Settings > Repairs** now warns you when two controllers' LED ranges overlap or leave a gap, and when WLED sends too few LEDs to reach all of a controller's lights. If you set it up that way on purpose, you can ignore the warning.


### Added

* allow one entry per Nanoleaf controller ([#51](https://github.com/funkadelic/ha-leafstream/issues/51)) ([76121a8](https://github.com/funkadelic/ha-leafstream/commit/76121a825b9408be7cb924f74667d6e2bbde673d))
* let each controller play its own range of WLED's LEDs ([#55](https://github.com/funkadelic/ha-leafstream/issues/55)) ([c8733fd](https://github.com/funkadelic/ha-leafstream/commit/c8733fdb8fed595d2f1a1bb2a57fdc71e7654d18))
* warn about LED range mistakes and short WLED frames ([#56](https://github.com/funkadelic/ha-leafstream/issues/56)) ([dc45409](https://github.com/funkadelic/ha-leafstream/commit/dc45409087ce5ee5cdc43e600a22a84601335804))


### Changed

* drop the fixed DDP port from entry settings ([#49](https://github.com/funkadelic/ha-leafstream/issues/49)) ([1239315](https://github.com/funkadelic/ha-leafstream/commit/1239315d4958439a53aeb4602b5c96ed21077501))
* drop the single-implementation mapper layer ([#47](https://github.com/funkadelic/ha-leafstream/issues/47)) ([2be5f3c](https://github.com/funkadelic/ha-leafstream/commit/2be5f3c2dd90841e95610ea8176eaa8bd2465528))
* give each diagnostic sensor its own 1 s refresh ([#48](https://github.com/funkadelic/ha-leafstream/issues/48)) ([9bc0e56](https://github.com/funkadelic/ha-leafstream/commit/9bc0e56a024b5a7c86f97863a3343471d67f3746))


### Other Changes

* bump astral-sh/setup-uv from 10.4.0 to 10.4.2 in the actions group ([#50](https://github.com/funkadelic/ha-leafstream/issues/50)) ([750578c](https://github.com/funkadelic/ha-leafstream/commit/750578c616e50a3a561638645958fa721dfbad9a))
* bump googleapis/release-please-action ([#54](https://github.com/funkadelic/ha-leafstream/issues/54)) ([8993fac](https://github.com/funkadelic/ha-leafstream/commit/8993fac922c63f9676ef1777fa57ca7d2edfc86d))
* bump pytest-homeassistant ([#53](https://github.com/funkadelic/ha-leafstream/issues/53)) ([3100651](https://github.com/funkadelic/ha-leafstream/commit/310065168bdedfe0370f552144500981a5674163))
* check bridge state rules over random event sequences ([#44](https://github.com/funkadelic/ha-leafstream/issues/44)) ([6833858](https://github.com/funkadelic/ha-leafstream/commit/68338589ad6774cdc76743ab68f9cfe1ae91db31))
* group Dependabot patch updates separately ([#52](https://github.com/funkadelic/ha-leafstream/issues/52)) ([8123dd5](https://github.com/funkadelic/ha-leafstream/commit/8123dd5205643a075742959ad6638f8d10072eed))
* retire the stream probe and document the controller probe ([#46](https://github.com/funkadelic/ha-leafstream/issues/46)) ([e63d49e](https://github.com/funkadelic/ha-leafstream/commit/e63d49eec8631ce3c651c3a34f2f14f9189d5db3))

## [0.5.1](https://github.com/funkadelic/ha-leafstream/compare/v0.5.0...v0.5.1) (2026-12-09)


### What's new

* If you change the controller's address or enter a new token, and the controller doesn't report a serial number, Leafstream now stops and asks you to delete the entry and add the controller again. It used to accept the change without confirming it was the same controller.
* The controller's own brightness, set in the Nanoleaf app or the built-in Nanoleaf integration, also dims WLED effects. Set brightness in WLED and leave the controller at full. The README now says this.
* The diagram in the README now fits a phone screen.


### Fixed

* refuse moving an entry to a controller that reports no serial ([#43](https://github.com/funkadelic/ha-leafstream/issues/43)) ([b8041ad](https://github.com/funkadelic/ha-leafstream/commit/b8041ad2b73914d7eaba08ffa4de018285462603))


### Changed

* tidy controller background tasks and probe token handling ([#39](https://github.com/funkadelic/ha-leafstream/issues/39)) ([5c1eccb](https://github.com/funkadelic/ha-leafstream/commit/5c1eccbc6c048ba4ca2f7b25024cef2e607932ff))


### Other Changes

* add architecture diagrams to the contributing guide ([#41](https://github.com/funkadelic/ha-leafstream/issues/41)) ([73d49e1](https://github.com/funkadelic/ha-leafstream/commit/73d49e17d5abad6a6962814f09bc45be99affbd6))
* redraw the diagram for phones and note controller brightness ([#42](https://github.com/funkadelic/ha-leafstream/issues/42)) ([926ec2d](https://github.com/funkadelic/ha-leafstream/commit/926ec2d2c802f40b81bde683b5d9d52942f5eedf))

## [0.5.0](https://github.com/funkadelic/ha-leafstream/compare/v0.4.1...v0.5.0) (2026-12-08)


### What's new

* Leafstream is now available in French and Spanish.
* The device page shows the controller's serial number, firmware version and hardware version.
* **Frames per second** is turned off by default on new installs because it records a new value almost every second while streaming, which adds thousands of entries to your history each day. Open the sensor from the device page and switch on **Enabled** to see it. Existing installs keep their setting.
* The README now has three automation examples, such as running a WLED preset at sunset and getting a message when the controller goes offline.
* Leafstream now meets Home Assistant's Gold quality scale. Setup errors show translated messages, and the sensors and the Paused switch have their own icons.


### Added

* add French and Spanish translations ([#38](https://github.com/funkadelic/ha-leafstream/issues/38)) ([4437529](https://github.com/funkadelic/ha-leafstream/commit/4437529f4120113200e5c26fa63a06537d17a075))
* meet the home assistant gold quality scale ([#35](https://github.com/funkadelic/ha-leafstream/issues/35)) ([154310c](https://github.com/funkadelic/ha-leafstream/commit/154310cac3d4fae265b307507ef9219e29c9bcc2))


### Fixed

* name the Nanoleaf controller in the reconfigure dialog ([#37](https://github.com/funkadelic/ha-leafstream/issues/37)) ([d98eee4](https://github.com/funkadelic/ha-leafstream/commit/d98eee4a8dbe8a28f749fc569ce86f80acdb8b86))

## [0.4.1](https://github.com/funkadelic/ha-leafstream/compare/v0.4.0...v0.4.1) (2026-12-08)


### What's new

* Setup and the Configure screen no longer ask for a DDP port. Leafstream always listens on UDP port 4048, the only port WLED sends to.
* Leafstream sends colors exactly as WLED outputs them and no longer has a Gamma setting. Set gamma in WLED with **Use Gamma correction for color** under **LED Preferences**, which is on by default.
* You can now delete a leftover Leafstream device from its device page.


### Fixed

* always listen for WLED frames on UDP port 4048 ([#33](https://github.com/funkadelic/ha-leafstream/issues/33)) ([009394b](https://github.com/funkadelic/ha-leafstream/commit/009394bc19f55cef50fd264ffdae1f86e22b2b56))
* let an old Leafstream device be deleted from its device page ([#30](https://github.com/funkadelic/ha-leafstream/issues/30)) ([936efba](https://github.com/funkadelic/ha-leafstream/commit/936efba604d0b4b01abbb0387a7e335f02372139))
* send WLED colors to the lights without a second gamma correction ([#34](https://github.com/funkadelic/ha-leafstream/issues/34)) ([4d65891](https://github.com/funkadelic/ha-leafstream/commit/4d65891a2854f4cdc1e250d1be163e60222fdb24))


### Other Changes

* clarify the README and expand WLED setup ([#32](https://github.com/funkadelic/ha-leafstream/issues/32)) ([43841cf](https://github.com/funkadelic/ha-leafstream/commit/43841cfe89083d71ee0a63cc3b9de3cc6f7b99b3))

## [0.4.0](https://github.com/funkadelic/ha-leafstream/compare/v0.3.2...v0.4.0) (2026-12-08)


### What's new

* A new **WLED** sensor reads **Connected** while frames arrive from WLED, even while Leafstream is paused. If the lights stay dark after setup, check it to see whether frames are reaching Home Assistant.
* Setup now shows a notice in **Settings > Repairs** for a Nanoleaf model that hasn't been tested, or one Leafstream doesn't recognize, with a link to a short form for reporting how it works. Once you've checked the lights, ignore the notice and it stays ignored.
* The README has a Terms section and explains why untested Essentials models work and panels don't.


### Added

* add a WLED sensor that shows when frames arrive ([#27](https://github.com/funkadelic/ha-leafstream/issues/27)) ([e8cbae3](https://github.com/funkadelic/ha-leafstream/commit/e8cbae30288ed2aed022e4e54eb97734e00437f1))
* show a Repairs notice for untested and unknown Nanoleaf models ([#28](https://github.com/funkadelic/ha-leafstream/issues/28)) ([228a875](https://github.com/funkadelic/ha-leafstream/commit/228a8756178a4f04693854b3b90c8e3dc4e4d66f))


### Changed

* fold the bridge pause state into one mode and split out frame sending ([#25](https://github.com/funkadelic/ha-leafstream/issues/25)) ([eddc661](https://github.com/funkadelic/ha-leafstream/commit/eddc661fd9bb66c86b421fe8a73a42fc3e62c614))


### Other Changes

* add a Terms section to the README ([#29](https://github.com/funkadelic/ha-leafstream/issues/29)) ([5ef8d22](https://github.com/funkadelic/ha-leafstream/commit/5ef8d2283ded013913deffca5cf0a06fb03b3f8e))
* check the whole error chain for the token ([#24](https://github.com/funkadelic/ha-leafstream/issues/24)) ([007dc4c](https://github.com/funkadelic/ha-leafstream/commit/007dc4c69aac0a8744a29d1b8a587daed7dfe775))
* say why untested Essentials models work and panels do not ([#23](https://github.com/funkadelic/ha-leafstream/issues/23)) ([a2cb13b](https://github.com/funkadelic/ha-leafstream/commit/a2cb13bacd994a3728c4133997d48c69f32e09cf))

## [0.3.2](https://github.com/funkadelic/ha-leafstream/compare/v0.3.1...v0.3.2) (2026-12-07)


### What's new

* When a request to the controller fails, Leafstream's error no longer carries the original failure, which could include your Nanoleaf token. The log never printed it, but other code reading the full error could.


### Fixed

* keep the token out of every controller request error ([#20](https://github.com/funkadelic/ha-leafstream/issues/20)) ([6795d02](https://github.com/funkadelic/ha-leafstream/commit/6795d026e5c536593ae48af7d84957c13c594202))


### Other Changes

* add build, coverage, release and license badges to the README ([#22](https://github.com/funkadelic/ha-leafstream/issues/22)) ([9cd207b](https://github.com/funkadelic/ha-leafstream/commit/9cd207b8535557f795a8c175d871dff853559024))

## [0.3.1](https://github.com/funkadelic/ha-leafstream/compare/v0.3.0...v0.3.1) (2026-12-07)


### What's new

* The README explains WLED, DDP and each setup step in plain language. It lists the untested models by name, says only the color LEDs in each puck are driven, says to power cycle the controller after adding or removing strings, and covers installing from the Marketplace on Home Assistant 2026.11 and later.
* Your Nanoleaf token stays out of the log when talking to the controller fails in an unexpected way. Leafstream logs a short warning that names the error instead.


### Fixed

* keep the token out of unexpected request errors ([#17](https://github.com/funkadelic/ha-leafstream/issues/17)) ([ffd74d1](https://github.com/funkadelic/ha-leafstream/commit/ffd74d1eb85e08f12ce529c6773aed6813ff1c1e))


### Other Changes

* explain the technical terms in the README in plain language ([#18](https://github.com/funkadelic/ha-leafstream/issues/18)) ([30bc94c](https://github.com/funkadelic/ha-leafstream/commit/30bc94c287888b28339d0f0f164438b7031dd10a))

## [0.3.0](https://github.com/funkadelic/ha-leafstream/compare/v0.2.1...v0.3.0) (2026-12-07)


### What's new

* After you add strings and raise WLED's LED count to match, Leafstream reads the new count from the controller and reloads itself, so the new pucks light up without a manual reload. If WLED's count is the one that's wrong, the log now says which count to set.
* A new LED count sensor on the device page shows how many LEDs Leafstream is driving.


### Added

* add an LED count sensor and re-read the count after lights are added ([#15](https://github.com/funkadelic/ha-leafstream/issues/15)) ([43e3e4c](https://github.com/funkadelic/ha-leafstream/commit/43e3e4cd06ddcb61f8ebbfa396839f98b54ccd89))


### Other Changes

* add mutmut mutation testing and a contributing guide ([#13](https://github.com/funkadelic/ha-leafstream/issues/13)) ([70202e7](https://github.com/funkadelic/ha-leafstream/commit/70202e75c06315ca834df21fd1a4634bf26ff87b))

## [0.2.1](https://github.com/funkadelic/ha-leafstream/compare/v0.2.0...v0.2.1) (2026-12-06)


### What's new

* Leafstream now shows its neon leaf icon in HACS and on the integration card, with a glow version for dark themes.
* The README setup steps now say to give the controller a fixed address if you enter it by IP, and that the DDP port is the one Home Assistant listens on.
* The README also has a new banner, a diagram of how WLED, Home Assistant and the lights connect, and an Open in HACS button.


### Fixed

* use the neon leaf as the integration icon ([#10](https://github.com/funkadelic/ha-leafstream/issues/10)) ([b0b4757](https://github.com/funkadelic/ha-leafstream/commit/b0b4757520d7327c99f955fb124ad6ff6d26cae8))


### Other Changes

* add the Leafstream banner and diagram to the README ([#12](https://github.com/funkadelic/ha-leafstream/issues/12)) ([4e6604b](https://github.com/funkadelic/ha-leafstream/commit/4e6604ba8dace68b149db5149b3f67d77e5c4060))
* tidy release jobs and add the open in HACS button ([#9](https://github.com/funkadelic/ha-leafstream/issues/9)) ([b2f8e3e](https://github.com/funkadelic/ha-leafstream/commit/b2f8e3e8722c7ceac64d7c04ab3eeabb5e8a26e1))

## [0.2.0](https://github.com/funkadelic/ha-leafstream/compare/v0.1.0...v0.2.0) (2026-12-06)


### What's new

* First release. Leafstream plays WLED effects on Nanoleaf Essentials lights, with each puck lit on its own, and you control them through the WLED integration you already use in Home Assistant. Tested on the Nanoleaf Permanent Outdoor Lights (NL73K3).
* Set it up from Settings > Devices & services. Setup can reuse the token from the core Nanoleaf integration, and the Configure screen sets the maximum frame rate, gamma and DDP port.
* Entities show whether it is streaming, the frames per second and an error count. Turning on Paused stops streaming so the Nanoleaf app or the core integration can take over the lights.
* If the controller drops off the network or restarts, streaming resumes on its own.


### Added

* manage tuning and the controller token from home assistant ([#3](https://github.com/funkadelic/ha-leafstream/issues/3)) ([e6f6a4a](https://github.com/funkadelic/ha-leafstream/commit/e6f6a4aa98b3a2738646e5fbdddb19bad4a83a00))
* show streaming status and controller health in home assistant ([#4](https://github.com/funkadelic/ha-leafstream/issues/4)) ([da808c7](https://github.com/funkadelic/ha-leafstream/commit/da808c7e1653313a7a34bcf20ccbcd81a0bea8f2))
* stream wled effects to nanoleaf essentials lights ([#1](https://github.com/funkadelic/ha-leafstream/issues/1)) ([485eb7f](https://github.com/funkadelic/ha-leafstream/commit/485eb7fe947eebda2098926ac935b3fbb839d8e9))
* tune streaming and keep it running on its own ([#2](https://github.com/funkadelic/ha-leafstream/issues/2)) ([ac767f9](https://github.com/funkadelic/ha-leafstream/commit/ac767f9bcd634523a71f165f31bad3e7459f6a18))


### Fixed

* drop the Last frame sensor and clarify WLED and token help ([#5](https://github.com/funkadelic/ha-leafstream/issues/5)) ([3f5eca9](https://github.com/funkadelic/ha-leafstream/commit/3f5eca9c2d8b1f2e703ef5da4f5ed87163e67113))


### Other Changes

* release leafstream through hacs ([#6](https://github.com/funkadelic/ha-leafstream/issues/6)) ([868b475](https://github.com/funkadelic/ha-leafstream/commit/868b475a5721261f4c90d0ae4f9c0cdb1a4953d7))
* show what's new on the release page ([#8](https://github.com/funkadelic/ha-leafstream/issues/8)) ([ce109dc](https://github.com/funkadelic/ha-leafstream/commit/ce109dc3750bb569c487928a368fd085718e2422))
