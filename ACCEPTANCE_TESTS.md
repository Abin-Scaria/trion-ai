# Day 14 acceptance

Automated coverage includes telemetry, history, process snapshots, frozen ML evidence and readiness gating, diagnostic recommendations, assistant tools and fallback, memory and feedback CRUD with disposable fixtures, owner authorization, voice lifecycle, and mocked power operations. Live read verification covers the direct API and Vite proxy. The owner archive was used only for read checks.

## One owner session

1. Open AI Assistant and unlock the owner session locally. Leave action authorization off. Confirm the microphone indicator is off. Explicitly enable push-to-talk only when ready, and pause before speaking until the HUD says Listening.
2. In a quiet room say “Check my CPU,” “How much storage is available?” and “Why is my laptop slow?” Repeat in typical background noise at slow, conversational and faster speaking speeds. Review each transcript, submit accurate commands and listen to the reply. Count attempts, correct and incorrect transcripts and missed commands. Record approximate latency from speech end to transcript and to audible playback.
3. Start a quiet capture and allow it to time out. Repeat with unrelated speech, mute during capture and cancel a capture manually. Verify speech playback does not open the mic. Try Stop speaking in the HUD during playback. Where practical, unplug and reconnect a removable input, refresh devices and verify recovery. No continuous recording is required.
4. Separately enable actions. Review and submit “Open Calculator” and “Open Chrome” if desired. Use the registered targets only. Save work before a separately authorized live power acceptance session. The automated suite exercises the countdown and cancellation with a fake executor. For a live countdown, use a session explicitly authorized for disruptive testing and cancel before submission. Test sleep and workstation lock only after separate owner approval.
5. Save one real diagnostic via System Memory, retrieve it in the local assistant, give feedback if appropriate and delete the records if desired. Check that deleted entries no longer appear. Confirm the keyboard-only and reduced-motion views are usable.
6. Hey Trion is unavailable on this build. Once a reliable detector exists, add exact-phrase, unrelated speech and similar-phrase trials. Record false and missed activations and timing. Avoid any live power action while testing detection.

Physical microphone attempts and audible playback observations were pending at the engineering checkpoint. No real lock, sleep, shutdown or restart was executed as a development test.

## Accessibility checks

Edge confirmed keyboard navigation and Settings-link focus, a visible desktop composer at 1366×768, no horizontal overflow at 390 px with 115% CSS zoom, reduced-motion handling and readable text states for voice and confirmation. Sampled foreground/background combinations ranged from 6.37:1 for orange on the HUD panel to 14.49:1 for titanium text. This was a targeted check. A manual screen-reader session remains outstanding.

## v1.0.0 owner handoff

The release leaves microphone capture, playback, real-world voice recognition, unverified launches and live owner archive work for one owner session. Test sleep and lock only with explicit consent. Keep Gemini disabled unless the owner chooses to configure and assess it. See the [release notes](RELEASE_NOTES.md).

## Desktop owner acceptance

1. Launch TRION from Start. Confirm dedicated window chrome, native title and the Obsidian startup checks. Open the AI Core and ask a local diagnostic question.
2. Verify configured motion, a real CPU/RAM/storage assessment, and the greeting only when deliberately enabled. Keep microphone consent separate. Check audible playback on the actual device.
3. Minimize or close to the tray. Open Assistant, Overview and Settings from the menu, then verify the chosen global shortcut. Check microphone disable and speaking mute in an authorized session.
4. Exit from the tray and verify the owned backend stops. Start with an independently running verified backend and confirm it is reused and preserved.
5. Enable Windows sign-in startup using the explicit native confirmation only if desired. Verify window and tray modes in separate owner-approved sign-in sessions. Disable the shortcut afterward if desired. No sign-out, restart, sleep or lock is required during normal automated testing.
6. Verify authorized System Memory retrieval and normal browser fallback. Keep live power operations outside this test.

## Day 17 · Vault

Verify the locked API Manager, then unlock with the local owner key and use throwaway test entries. Check masked display, alias/scope/priority changes, enable/disable, replacement, cancellation, and deletion. Review Activity and Settings. Remote probes require a separate confirmation and approved credentials in the local UI. Catalog verification establishes endpoint access. Live provider validation and cross-user DPAPI acceptance remain pending.

## Day 18 · Gateway and Day 19 contract

Unlock API Manager with the owner key. Open Gateway, check the local installed Ollama model if available, start the listener, issue a token for a disposable client and copy the endpoint. Use `http://127.0.0.1:8765/v1` as base URL, `trion-auto` as model and `Authorization: Bearer <gateway token>` in the client. Request `GET /v1/models` and `POST /v1/chat/completions`. Text can be streamed with `stream: true`. A streamed error ends the response without `[DONE]`. Remote compatibility and live Ollama inference remain acceptance items. Start the listener again if its backend was restarted.

Check request metadata for unknown versus provider-reported tokens. Revoke the disposable client and verify its requests fail. Stop the listener and confirm the telemetry dashboard remains available. Built-in coding-tool configuration remains Day 19. Live cloud testing requires provider consent and verified billing protection.

## Day 19 · Coding tool integrations

Test with a disposable profile. Unlock API Manager, start the Gateway, refresh detection and review Connect OpenCode. Inspect the planned provider and optional global default change before approving. Confirm the model lookup is verified and the unrelated configuration and comments are preserved. Restore or disconnect and test token revocation. With an external edit in the fixture, verify that disconnect leaves the edit intact and that restore refuses a conflict. Check Activity for sanitized records.

Manual clients should select the OpenAI Chat Completions protocol and fetch `/v1/models` using their scoped token. Check the resulting verification and last authenticated timestamp. A clipboard copy or a saved config is insufficient evidence of connection.

Use a standard-user Windows session that permits ordinary file ACL operations for the integration tests. A restricted sandbox may deny or virtualize those changes. TRION verifies the applied DACL before writing any token or staging configuration contents.

## Day 20 · Activity Center

Use a disposable profile. Verify locked activity rejects ownerless and cross-origin requests. Open **API Manager → Activity** after unlocking, then check filtering, date ranges, cursor navigation, paused updates, visibility-aware polling and chronological details. Use mock upstreams to exercise issued clients, successful and blocked failover, unknown usage and known provider tokens. Compare logical request counts to dispatch attempts. Validate that download/copy exports are sanitized and that clearing history does not release billing or quota holds. Check the tray with an isolated backend.

## Day 21 · TRION Live

With explicit microphone consent, open AI Core → TRION Live, unlock owner controls, grant microphone access and start. Read a CPU question and verify the audible answer. Confirm the next turn begins after playback and use Interrupt while speaking. Test silence, noise, mute, changed default audio device and minimized-window teardown. Record elapsed time and false or missed turns in each condition. Verify silent Calculator commands and a countdown cancelled before dispatch. Obtain separate approval for disruptive execution and physical lock or sleep tests.

## Day 22 · TRION Vision

Open AI Core → TRION Live. Unlock owner controls, start Live and authorize a disposable window. Choose the correct source in the picker, inspect one frame, ask where the Settings label appears, change the fixture and ask what changed. Verify fresh OCR bounds and that Stop releases the operating-system capture indicator. Choose an independently authorized UI Automation target and confirm a known button appears with its pattern metadata. Verify a password fixture returns no elements. Confirm no screen text, labels or images enter the Activity Center. Repeat for a test monitor, resize, close, minimize, lock and resume only with owner approval. Cloud dispatch and physical voice are separate gates.

## Day 23 · Computer Use

From Live, open the TRION Workbench. Choose its window in Vision, then grant individual operations and a temporary emergency shortcut if desired. Try Click Settings, Wait for Settings, Select Details and Scroll Down. Enable and test Focus Notes, Type Text and Press Enter with disposable text. Use the three-second delay from the HUD when needed to bring the Workbench forward. Test Each Pointer Test command against the labeled surface. Compare expected and verified results, then use Stop Computer Control and confirm the Workbench closes. Repeat screen-scope revocation and expiry. Keep physical hotkey, multi-monitor, lock and suspend tests under separate owner acceptance.

## Day 24 · Companion and workflows

Open native Live, unlock it, and start a text-only session. Check that the dashboard hides and the orange companion appears. Switch to an ordinary application, drag and resize the companion, and restore the dashboard through the companion or Ctrl+Alt+T. Start voice only with owner consent and verify mute, audible output and closing. Grant Vision and Workbench permissions in the dashboard, review a workflow, then approve it. Pause after a step, confirm resume, cancel, and verify the emergency control stops Live. Moving to the orb releases capture and Workbench authority. Verify lock, resume, physical stop shortcut and multi-monitor behavior in the owner acceptance phase.

To activate the new build after approval, keep existing data in place. Stop only the owner-managed TRION instance using its exit or managed launcher, confirm the collector released its lock, and start the updated instance once. Check health, telemetry freshness and the new Live route before enabling microphones or graphics capture.


## Day 25 owner acceptance

After verified activation, confirm startup, tray, Ctrl+Alt+T, a single desktop window and uninterrupted telemetry. Start a local text-only Live session, minimize, drag the companion, switch applications, ask for CPU and restore. Have the owner authorize the physical mic separately. Check device discovery, Indian English commands, audible output, listening after playback, mute, interruption, ending Live and resource cleanup. Record attempts, misses and latency. Try Calculator only with authorization. Acoustic barge-in remains unavailable.

With fresh permission, use a disposable window in the dashboard picker. Check sharing, second monitor and DPI, then see permission clear when floating. Restore to grant it again. Run a Workbench fixture, verify scope and progress, and use the physical emergency shortcut. Check disconnection, restore, End Live and desktop exit. Verify lock, unlock, sleep and resume only with specific prior approval. Test the owner gateway and OpenCode only if authorized and already configured. Keep Malayalam, Manglish and wake detection listed as unavailable.


## Day 26 physical owner results

| Scope | Owner result |
| --- | --- |
| Desktop startup, monitoring, tray, Ctrl+Alt+T, Live text, orb drag and restore | Awaiting owner participation |
| Physical microphone, English recognition, audible playback, listening after playback, mute and stop | Awaiting owner participation |
| Screen picker, local OCR, read-only UI Automation and Workbench | Awaiting owner participation |
| Workflow pause, resume, cancel, physical emergency stop and resource cleanup | Awaiting owner participation |
| Multiple monitors and DPI | Awaiting owner participation and hardware |
| Lock and sleep recovery | Awaiting separate owner authorization |
| Cloud audio, wake phrase, Malayalam and Manglish voice, acoustic barge-in | Not available |


## Day 27 · Owner participation

Owner deployment and physical checks are pending. The current owner desktop remains on the prior runtime.

| Check | Day 27 owner result |
| --- | --- |
| Preview launch, startup assessment, telemetry, diagnostics, System Memory, API Manager, Activity Center, Settings, tray and relaunch | Awaiting owner activation |
| Live, topmost and non-focus-stealing orb, drag, switch applications, CPU question, restore and cleanup | Awaiting owner activation and participation |
| Physical microphone, English phrases, mute, listening after playback and release | Awaiting separate consent and participation |
| Audible speech, intelligibility, volume, interruption and completion | Awaiting owner confirmation |
| Picker, approved disposable window, local OCR, read-only UI Automation and revocation | Awaiting separate screen consent |
| Workbench Settings, Details, Notes, scroll, verified workflow, pause/resume/cancel | Awaiting separate Computer Use consent |
| Physical emergency stop and dispatch cleanup | Awaiting owner participation |
| Multiple monitors, DPI, lock and sleep recovery | Hardware-dependent. Lock and sleep require separate approval. |

For physical stop, verify the shortcut shown on the actual Workbench authorization screen. The default is Ctrl+Shift+F11 when that shortcut is explicitly granted. In a disposable workflow, have the owner press it and measure time until the task and lease stop. Record any already-dispatched effects separately. For physical audio, ask the owner to confirm each recognized phrase and that playback was audible and intelligible. Restore the dashboard and grant fresh screen and Workbench consent after floating.


## Day 27 · Activation and guided acceptance

Owner activation passed. The native startup assessment and AI Core loaded against fresh telemetry. System Memory and API Manager rendered their locked entry states, and the Activity section remained behind owner authorization. Direct loopback checks verified access with the existing owner key and refusal without it.

Owner-guided tests proceed one at a time. The first test asks the owner to unlock locally, float a microphone-disabled Live session, obtain a CPU response and restore the dashboard. Require the owner's observed result before recording a pass. Physical microphone capture, audible playback, screen capture, Workbench and physical emergency stop each require their own observed result.

The owner browser smoke check rendered all ten primary routes. Activity displayed its owner lock. Direct API checks confirmed owner-key authorization for System Memory, API Manager, Activity and Live.

### Owner-reported floating orb result

**Passed in the owner’s session:** Start Live automatically hid the dashboard. The orb appeared, could be dragged, and accepted text. The backend returned a current CPU value of 11% during the test.

**UI findings:** Text entry uses a legacy Windows dialog. Answers use a Windows message box and appear only after selecting **Read latest response**. The response language was unnecessarily technical. The interface did not match the Obsidian HUD.

The owner did not report topmost behavior during application switching or dashboard restoration. The automated desktop check below covers both with disposable windows.

### Physical English voice

- **Audible playback — Passed.** The owner heard TRION speak through the laptop speakers. This verifies playback, not complete voice interaction.
- **Physical recognition accuracy — Failed on the current attempt.** The owner asked a CPU question and saw `Heard: When`. TRION then spoke a generic diagnostic fallback.
- **Pending:** physical microphone quality and signal levels, CPU and RAM recognition after the fix, mute and unmute, capture release on ending Live, and checking for speaker-to-microphone echo. Device-free fixtures do not satisfy these checks.

### Automated Day 27 acceptance

| Scope | Result and evidence |
| --- | --- |
| Dashboard and live owner backend | 43 Edge tests passed with retries disabled. Navigation covered all ten primary routes. Telemetry rendered through Vite. The System Memory and feedback browser checks used authorized reads, and API Manager, Activity Center and Live authenticated reads passed on the owner backend. |
| Native desktop | 43 WebView2 and WinForms checks passed in a disposable profile. Starting Live automatically hid the dashboard. The orb moved via WinForms drag handlers, saved its position and stayed above a focused disposable window. The native text dialog produced a current CPU response in the orb without reopening the dashboard. The response still requires **Read latest response** to display. Restore, duplicate orb rejection, session revocation, tray, single instance and managed backend recovery passed. |
| Screen capture, OCR and UI Automation | Edge selected a uniquely titled disposable window and Windows OCR read its Settings text. UI Automation found an accessible button and withheld results for a separate password-field fixture. Mocked browser tests covered the capture consent and track cleanup paths. |
| Computer Use and emergency stop | The Windows Workbench passed bounded UI Automation and targeted pointer operations. A combined Edge test captured the disposable Workbench without audio, read it with Windows OCR, verified three workflow steps and stopped the session. Workbench closed, Vision authorization was revoked, the video track ended and the isolated collector released its lock. The first run used the wrong button label after capture changed the permission state. The rerun accepted the current label. A separate addressed Windows hotkey message closed a disposable Workbench in 499 ms. |
| Audio and resource cleanup | Windows listed one microphone. Five in-memory Windows speech prompts reached the correct CPU, RAM or storage response. Device-free synthesis passed. Simulated audio verified mute, release, stop, and the 350 ms wait before capture resumes after speech. The physical CPU attempt remains Failed. Audible playback remains owner-confirmed Passed. |
| Security and preservation | 173 backend tests passed with native Workbench and device-free speech tests enabled. Native owner and origin checks passed. SQLite integrity passed on schema 7. Five owner archive tables and 15 protected sidecar checks matched the activation baseline. One loopback collector continued publishing. |

[Floating orb](data/day16-auto27-dfe9c1/verification-orb.png) · [Live permissions](data/day16-auto27-dfe9c1/verification-live-locked.png) · [Disposable OCR window](data/day22-window-2b01dd3/synthetic-capture.jpg) · [Completed Workbench workflow](data/day27-window-0b09b2db40/workflow.png). These captures stay in the ignored local data directory.

### One remaining owner acceptance session

The owner approved rotation and the speech deployment. The owner stopped the physical run before either question completed and requested that the microphone stay off. The Live endpoint confirmed the ended state and the backend had no remaining speech worker. This run did not establish microphone quality, device release after active capture, or mute and echo behavior. The earlier owner-confirmed audible playback pass and failed CPU recognition remain on record.

The local acceptance window prompts for “Check my CPU” and “Check my RAM” after the owner starts the microphone test. Stay quiet during each answer and for five seconds afterward. The test checks for unexpected turns, mutes and resumes capture, ends Live and checks worker cleanup. The owner can stop the test at any time. Confirm whether both answers were audible and relevant.

### Post-deployment regression

The owner-only backup passed SQLite integrity checks before rotation. The new key passed five direct owner checks. The previous key and unauthenticated requests received 403. The browser proxy and the single desktop-managed collector served fresh telemetry. All 77 affected backend tests and 43 Edge tests passed. Windows speech tests used in-memory fixtures and null-output synthesis. The physical microphone session is tracked separately above.

## Day 28 · Automated acceptance

The isolated WinForms and WebView2 build passed 48 checks. Start Live hid the dashboard, the orb moved and saved its position, and one click expanded or collapsed the conversation. The native panel displayed a current CPU answer automatically and retained it across collapse. The displayed value matched the collector. The first attempt to check stacking required another window to gain focus and failed. The revised test compares the two windows' Z-order and separately checks the collapsed orb's non-activation flag.

The Vision button restored the dashboard with a fresh consent requirement. The isolated Edge workflow captured only its own disposable Workbench window, recognized local text, verified three steps and stopped Live. The video track ended, the Workbench closed and the test collector released its lock. Two pointer runs failed on different commands. A separate diagnostic run completed all ten actions with the Workbench in the foreground. The executor's focus and hit-test safeguards remain in force.

The 43 Edge tests passed without retries. The initial backend run exposed an available-RAM wording error and a simulated speaker waiting indefinitely. The fix uses the same validated RAM sample for total and used capacity. The test now releases the simulated speaker. History tests check repeated questions, duplicate request IDs, retry handling, visual privacy and session cleanup.

Local captures include the [collapsed orb](data/day16-final28-7c4b69/verification-orb.png), [expanded conversation](data/day16-final28-7c4b69/verification-panel.png) and [verified workflow](data/day28-window-c77c1041b0/workflow.png). These are ignored test artifacts. The microphone remained off. Physical recognition and acoustic feedback checks are pending.

The final backend run passed all 176 tests in 116.26 seconds with the Windows Workbench and device-free speech tests enabled. It ran without concurrent UI tests. The prior pointer failures remain intermittent. The diagnostic run did not establish their cause.

## Day 29 · Application acceptance

- Windows Calculator verified the Standard display for `12 + 7 = 19` in a newly launched window. The initial suite hit a race between the frame and its child process. The adapter now waits for the child within the launch deadline. The verified leftover test window closed and the ten-test rerun passed.
- Chrome 159.0.8154.113 and Edge 159.0.4402.78 opened isolated browser contexts. Navigation, search URL construction and visible text passed against synthetic pages. No public search or page request was necessary. Browser interaction uses Playwright navigation within the private context. Physical address-bar typing remains untested.
- Notepad 11.2609.11.0 was already open. The guard rejected the existing process. The new temporary editor path remains experimental. VS Code 1.101.2 opened a fresh scratch file in an isolated profile. The editor exposed no verified writable UI Automation control. The test closed the empty window. Editor actions remain disabled for VS Code.
- The final suite passed 188 backend tests, 44 Edge tests and 52 isolated native checks. TypeScript, the Vite build and native Release build passed. Tests covered wrong identity, focus and bounds, task expiry, replay, pause, resume, cancellation, emergency stop and recovery. The native review check rejected approval from the hidden companion and cancelled the pending task.

Screenshots are local test artifacts. [Application review](data/day16-final29-a99bb9/verification-review.png) · [Live conversation](data/day16-final29-a99bb9/verification-panel.png) · [Orb](data/day16-final29-a99bb9/verification-orb.png).
