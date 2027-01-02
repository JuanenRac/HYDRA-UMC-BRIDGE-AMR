# Changelog

All notable changes to this project are documented here.

## [Unreleased]

## [0.2.7] - The global stop is obeyed as shipped and pauses the vehicle

- Documentation: the server now announces the global stop as it comes (`HYDRA_UMC_SAFETY_PUBLISH_STOP=0` turns that off), while its MQTT bridge is on (off by default).
- **Obeying the global stop is now the factory setting:** the bridge follows the announcement of the server without being asked; `HYDRA_UMC_AMR_GLOBAL_STOP` set to `0`, `false`, `no` or `off` switches it off. With a vehicle named, an announced stop sends it `startPause` once; with none named nothing is sent. Where no stop is announced nothing is refused (unless the strict switch is on); a warning in the log says the state of the stop is unknown. With the access list of the broker on, allow the user of the bridge to subscribe to `hydra/swarm/safety/estop`. Not tried with a real vehicle.
- **A global stop now also pauses the vehicle:** when the bridge follows the global stop (`HYDRA_UMC_AMR_GLOBAL_STOP=1`) an announced stop sends `startPause`, once per stop and again after a reconnect. On by default; `HYDRA_UMC_AMR_GLOBAL_STOP_PAUSE=0` switches it off. Nothing is resumed when the stop ends. Tested with fakes, never with a vehicle; not a safety function.
- **The zone interlock no longer lets an unknown node through:** while any zone is occupied, or the occupancy cannot be read, a vehicle heading to a node that is not in the plant graph (an order by coordinates) is paused. `HYDRA_UMC_AMR_INTERLOCK_UNKNOWN_NODE=ignore` keeps the old behaviour.
- **`cmd/stop` and `cmd/pause` act:** with the job entry on, `stop` publishes `cancelOrder` and `pause` publishes `startPause`; `resume` is refused. Tested with fakes, never with a vehicle.
- **A store that fails no longer says no to an order already sent**, and an `actionStatus` that is not text no longer raises.
- **The broker knows when the bridge dies:** `availability` is `online` on connection and `offline` as the Last Will. Job results are published at QoS 1.
- Documentation: the bench test of the global stop says what the bridge really does.
- **A stop that arrives late still stops:** with signed commands on, an ABORT whose signature is good is acted on even after it has expired, and each one is logged as a warning that starts with `AUDIT`; any other expired job and a bad signature are refused as before. This comes with the SDK release 0.8.0.4: every reference to HYDRA-UMC-SDK in this repository names the tag v0.8.0.4. Tested with fakes, never with a machine.
- **The signed commands switch is obeyed:** with `HYDRA_UMC_AMR_SIGNED_COMMANDS=yes` every `cmd/job` must be signed with the key in `HYDRA_UMC_AMR_COMMAND_KEY_FILE`, and without a usable key the bridge does not start. Before, the switch was accepted and unsigned jobs still ran. It stays off by default.
- Repository structure: the number of automated tests shown in the tree and in the picture is the current one (303).
- READMEs: the number of automated tests is the one of the last run on GitHub (303).

## [0.2.6] - An abort is always sent and every job phase is its own order

### Fixed

- **An ABORT is always sent to the vehicle:** also when it carries `goal_node` and when the store of job keys is locked or broken.
- **Every phase of a job is its own VDA 5050 order:** the `orderId` is the job id plus a short mark of the job key, so a vehicle no longer drops the second and third order of the same job.

- READMEs: the safety note says which real machines motion commands have moved (a 3D printer and a pick and place machine, not a CNC or a laser).

### Changed

- The README files in the eight languages state the current number of automated tests, 297.
- The SDK is pinned to its release 0.8.0.2: every reference to HYDRA-UMC-SDK in this repository names the tag v0.8.0.2.
- The copy of the document policy takes the canonical text of the SDK: a `package.json` that does not hold what is expected is refused with a message instead of raising.
- The lock of the shared tools records the current text of the shared files.
- The lock of the shared tools records the current text of `tools/status_lights.py` and `tools/universal_readme_check.py`.
- The name and e-mail of the author are now in the file headers.

## [0.2.5] - Pinned to SDK 0.8.0.1 and shared tooling refresh

- **The SDK is pinned to its release 0.8.0.1:** every reference to HYDRA-UMC-SDK in this repository (dependency pins, workflow downloads and the lock file where there is one) names the tag v0.8.0.1.
- **The shared project tool and validator are refreshed:** `doctor` counts a CHANGELOG note written right under the version heading, and the ecosystem release check reports a clear problem when `repositories` is not a list.
- **The README is regenerated from its source:** the iOS app is listed as SwiftUI in the related repositories, in the eight languages.

- **The shared tool lock no longer names the removed workflow:** `tools/shared_tools.lock.json` drops `dashboard-dispatch.yml`, which is not part of the repository any more.

- **No workflow runs on a timer any more:** the scheduled triggers (and the notice sent to the central dashboard, where there was one) are removed, so GitHub Actions only works on the software of this repository when it changes or when a person starts it.

## [0.2.4] - Hardening and fixes

- **The SDK is pinned to its release 0.8.0.0:** every reference to HYDRA-UMC-SDK in this repository (dependency and workflows) names that tag.

- **A vehicle inside a zone that becomes occupied is now paused:** the zone interlock only paused a vehicle that was about to enter an occupied zone, so one already driving in it kept going. `HYDRA_UMC_AMR_ZONE_INSIDE=ignore` restores that (default `pause`). Tests against fakes; not run on a vehicle.

- **The settings announced by the server can no longer switch a protection off:** `"zoneInterlock": false` and `"zoneUnknown": "ignore"` are ignored and said in the log; switching them off needs the environment of the host and a restart.

- **A number too large for a float is refused instead of failing with an overflow:** every check of a finite number now goes through one helper, and a test keeps `math.isfinite` from being called anywhere else in the package.

- **The coverage floor of the tests follows the measured value:** it goes from 90 to 96 percent, so a drop in the coverage of the tests is caught by the CI.

## [0.2.4]

- Successful incremental build: synchronized package metadata and `hydra-umc.project.json`.

## [0.2.3] - A silent vehicle leads to a pause and a signed release of the global stop

- **The silence of a vehicle or of the zone source now leads to a pause:** the zone interlock looked at the vehicle only when a message arrived. It is now also run on a timer (`HYDRA_UMC_AMR_ZONE_TICK_S`, default 1 second, `0` switches the timer off), so an occupancy that ages out is acted on, and a vehicle that falls silent with a blocked zone ahead is sent `startPause` from its last known next node (`HYDRA_UMC_AMR_ZONE_SILENCE_PAUSE=0` turns that off). Nothing is resumed from a state that is not current. The interlock itself stays off by default; not run against a real AGV.
- **The switches announced by the server survive a restart:** the counter of the last signed settings message and the values it carried are kept in a state file (`HYDRA_UMC_AMR_SETTINGS_STATE_FILE`, or the settings key file with `.state.json` after its name), so a restart neither forgets the replay counter nor comes back less strict: the zone interlock switched on and the `pause` answer to an unknown occupancy are applied again at the start; anything that relaxes the bridge needs a current signed message. A message that arrives expired is now said in the log.
- **The SDK is pinned to its 0.7.6 release:** the dependency line of `pyproject.toml` and the workflows name the tag `v0.7.6` instead of a commit. With a key file for the global stop, the shared guard of that release keeps the newest signed announcement it accepted on disk across restarts.
- **The signed release of the global stop is remembered across restarts:** with `HYDRA_UMC_AMR_GLOBAL_STOP_KEY_FILE`, the bridge keeps on disk the newest signed announcement it accepted and the `READY` in force, so an old signed `READY` published again after a restart ends nothing. A file that is damaged, altered or made for another key or topic keeps the bridge still until an operator removes it and restarts; when it cannot be written a `READY` is not believed; a bridge that was stopped starts stopped. Without the variable the file is in `$STATE_DIRECTORY` (systemd), else in `$XDG_STATE_HOME/hydra-umc` or `~/.local/state/hydra-umc`; in a container keep it on a volume. `HYDRA_UMC_AMR_GLOBAL_STOP_STATE_FILE` names the file. The SDK pin moves to the commit that carries it.
- **Only a signed release ends the global stop, when asked:** with `HYDRA_UMC_AMR_GLOBAL_STOP_KEY_FILE` every `SAFE_STOP` is obeyed as before and a `READY` counts only when the server signed it with that key. Off without a key file. It needs the SDK version that carries the signed announcement.

## [0.2.2]

- **The status table of the README shows the exact test count as confirmed:** the table is regenerated from the recorded data, so the Tests line is green for a count that was collected and that a workflow runs. The README and its seven translations are regenerated.

- **The test counts of the README and the file tree are current.** The README and its seven translations are regenerated.

- **The zone interlock reads an optional `known: false` in the occupancy message as UNKNOWN:** an emitter that cannot see the zones can now say so, and an empty list is no longer taken as "free" in that case (the `pause` or `ignore` policy for an unknown reading applies). A message without the field reads as before, and a `known` that is not true or false makes the message unreadable.

- **A vehicle state that lacks the required fields reads as OFFLINE, and an abort is sent again when its key was already seen:** a `state` with only the manufacturer and the serial number used to read as IDLE because every missing field took the permissive value (automatic mode, no emergency stop, not driving); it now needs the operating mode, the emergency stop, the field violation, the driving flag and the node and action lists. An ABORT job whose idempotency key had been handled before (its first attempt failed to publish or died half way) used to get the stored answer or a refusal and no `cancelOrder`; it is now published again, while every other job keeps its once-only handling. 3 new tests.

- **The zone interlock sends a pause again while the vehicle does not confirm it, and does not believe a stamp from the future:** a `startPause` was marked as done as soon as it was queued, so a lost message or a refusal left the vehicle driving into an occupied zone with nothing more sent. It is now sent again every `HYDRA_UMC_AMR_ZONE_PAUSE_RETRY_S` seconds (default 2) while the zone stays blocked and the state does not say `paused`. A message stamped more than `HYDRA_UMC_AMR_ZONE_MAX_FUTURE_S` seconds (default 2) ahead of the local clock is ignored, so one such message can no longer pin an old reading as fresh and make every later message look like a replay. 3 new tests.

- Successful incremental build: synchronized package metadata and `hydra-umc.project.json`.

## [0.2.1]

- **The MQTT connection helper passes a plain callable to the SDK retry:** `open_mqtt_client` wrapped `client.connect(...)` in a lambda that returns the paho result code, which the type check of the SDK helper (`Callable[[], None]`) refused; a small function that ignores the result now does the connect. No behaviour change.

- **The SDK pin and the shared tools are up to date:** the SDK dependency names the newest release tag, and the shared tools are the canonical copies again.
- **A job whose first attempt left no answer can be looked up instead of refused, off by default:** with `HYDRA_UMC_AMR_IN_DOUBT_CONSULT=1` (or `in_doubt_consult=True` on `AmrJobEntry`) a repeated idempotency key that was claimed but never answered (for example after a restart in the middle of a job) is answered with the state the vehicle reports now (`in_doubt`, `machine_state`, `last_node` when known, `published: false`). The order is never published again, the reading is stored so a further repeat gets the same answer, and a vehicle that reports no state leaves the repeat refused. Without the switch the repeat is refused exactly as before. Tested with a scripted state (`tests/test_in_doubt_consult.py`, simulation only).

- **The SDK pin moves from v0.5.9 to v0.6.4:** `pyproject.toml` and the workflows that check the SDK out (`ci.yml`, `simulation.yml`) name the same release, so the contract fixtures and the client the tests run against are the ones the SDK publishes today (job intake with its in-doubt policy, the CAN OTA progress contract, the release digest and the pin checker). `tools/bump_version.py` takes the shared copy with a single entry point. No bridge behaviour changes; the existing tests pass unchanged against the new release.
- **The shared tools and the CI jobs have time limits:** the project tool, the validators and the build test pass a timeout to every child process (`HYDRA_UMC_GIT_TIMEOUT_S`, 120 s by default, and `HYDRA_UMC_COMMAND_TIMEOUT_S`, 3600 s by default; a value that is not a positive number means the default), and the baseline and notify jobs of the workflows carry `timeout-minutes`, so a stuck step ends with a message instead of holding a runner.
- **A job that needs an action the vehicle says it cannot do is refused before anything is published:** the job entry takes the `supports_action` of the observer (the factsheet is still opt-in with `HYDRA_UMC_AMR_FACTSHEET=1`) and, when the factsheet is known and does not list the action type a dispatch would send (`pick`, `drop`), answers `allowed: false` with the type named and publishes nothing. An unknown factsheet never refuses, a movement carries no action type, and `cancelOrder`, `startPause` and `stopPause` are never refused. `HYDRA_UMC_AMR_FACTSHEET_GATE=0` (or `factsheet_gate=False`) turns the gate off. `tests/test_factsheet_gate.py` (9 tests, simulator evidence only; no vehicle has answered a factsheet request).
- **Tests of the plant graph:** every refusal of a malformed graph or planner path, the shortest route checked against an independent all-pairs computation on random graphs from a fixed seed, the route length limit and the parts of a VDA 5050 order (`tests/test_plant_graph_properties.py`, part of the simulation bench). CI now measures coverage with a floor.
- **The observer can keep the factsheet of the vehicle, off by default:** with `HYDRA_UMC_AMR_FACTSHEET=1` (or `factsheet=True`) `Vda5050Observer` also subscribes to the `factsheet` topic and exposes `factsheet`, `supported_action_types` and `supports_action(type)`, so a caller can tell an order the vehicle cannot run before sending it. A vehicle without a factsheet answers "unknown" (None), never a yes; a message of another vehicle, an oversized or an unreadable one is ignored. Off, the subscriptions are unchanged. Tested with the emulator and fake messages; no real vehicle or fleet manager was involved.

- Successful incremental build: synchronized package metadata and `hydra-umc.project.json`.

## [0.2.0] - Plant graph from the path planner and a shift scenario

- **README: the platform statement:** a note says that where the README speaks of the CM5 it means the pilot bench that runs today, and that the target platform of HYDRA-UMC, an NVIDIA Jetson Orin NX 16 GB, is a design that has not been built or tested.
- **The tests have a coverage floor of 94 %:** `tools/coverage_floor.json` holds the measured line and branch coverage of the bridge, rounded down (94.5 % measured in the CI environment), and `python tools/hydra_project_tool.py coverage` warns when it falls below it (a warning, not a CI check). Tooling only: no behaviour changes.
- **How the real MQTT client routes each message is tested without a broker:** `tests/test_open_client_routing.py` (14 tests) replaces paho with a small fake and checks what the job entry, the zone interlock, the remote settings and the observer subscribe after a connect, that each message goes to one part only (the settings before the jobs, the jobs before the zones, the state last), that a state message also steps the interlock and publishes the observed state, that an unowned topic is ignored, and that a refused login, a broker that never answers, a password without a user name and a missing paho are clear errors that stop the client loop. Line coverage of `mqtt_transport.py` goes from 86 % to 97 % and of the bridge from 94 % to 96 %.

- **A plant graph can be made from the waypoints of the path planner:** `PlantGraph.from_path_planner()` takes the `{"status": "ok", "path": [...]}` output (or the bare list of waypoints) and returns a graph with one node per waypoint and the edges between consecutive ones, two-way or one-way; a planner error, a path of fewer than two waypoints or a bad coordinate is refused. The own JSON of the bridge stays the file format. `tests/test_path_planner_graph.py`, also in the simulation bench. Simulator evidence only; no vehicle has driven such a route.

- **A shift of jobs against the AGV emulator with the vehicle's own state as the gate:** `tests/test_shift_scenarios.py` runs move, load, move and unload orders through the real coordinator, publisher and observer, feeding the emulated vehicle's state and connection messages back to the observer, and injects a field violation in the middle of a drive, an emergency stop with a cancel, a manual mode, a broken connection and a silent vehicle. Simulator evidence only; nothing has run against a real AGV or fleet manager.
- **A visible simulation bench:** the workflow "Simulation bench" runs the emulators and fakes of the bridge without hardware on every push, by hand and once a week; `docs/SIMULATION.md` says what it exercises and what it cannot show.

## [0.1.9] - The build test of the repository compiles only on CI or when allowed: for the stacks that compile (rust, go, android, flutter, firmware-c), tools/buildtest.py prints BUILDTEST=SKIPPED with exit status 2 on a plain PC, never a... (and 6 more changes)

- **The build test of the repository compiles only on CI or when allowed:** for the stacks that compile (`rust`, `go`, `android`, `flutter`, `firmware-c`), `tools/build_test.py` prints `BUILD_TEST=SKIPPED` with exit status 2 on a plain PC, never a pass; `ALLOW_LOCAL_BUILD=1` allows it and a CI runner always may. The `python` and `node` stacks are not locked.

- **The settings of the server are signed:** the retained settings message (schema 2) carries a counter (`seq`), `issued_at_ms`, `expires_in_ms` and an HMAC-SHA256 `signature` of the shared signed-command format of the SDK, made with the key of the server for this bridge. The bridge keeps that key in the file named by `HYDRA_UMC_AMR_SETTINGS_KEY_FILE` and follows the topic only when the host allows remote settings AND the key is usable; even with `HYDRA_UMC_AMR_REMOTE_SETTINGS=1` an unsigned message (or one of the old unsigned format), one signed with another key, altered afterwards, expired, issued in the future, asking too long a life, or older than the last one applied (a replay) changes nothing. 9 more tests.

- **The switches of Server Admin reach the bridge:** the bridge listens to the retained topic `hydra/bridges/amr/settings` and applies `publishState`, `publishOpcua`, `zoneInterlock` and `zoneUnknown` (`pause` or `ignore`) - the same as `HYDRA_UMC_AMR_PUBLISH_STATE`, `HYDRA_UMC_AMR_PUBLISH_OPCUA`, `HYDRA_UMC_AMR_ZONE_INTERLOCK` and `HYDRA_UMC_AMR_ZONE_UNKNOWN` - without a restart. It listens only when the host of the bridge allows it with `HYDRA_UMC_AMR_REMOTE_SETTINGS=1` (off by default); otherwise the topic is not even subscribed and the environment keeps deciding. A message that is too large, unreadable, of another schema or with a value of the wrong type changes nothing. Switching the interlock off leaves a vehicle that it paused paused. 9 more tests.
- **A job can name a goal node and get a route over the lanes of the plant:** with `HYDRA_UMC_AMR_PLANT_GRAPH` pointing to a JSON graph (nodes, directed edges, optional zones), a job with `goal_node` is planned from the node the vehicle last reported to that node on the shortest route and published as one VDA 5050 order with every node and edge, through the same gate and global stop as any movement. A vehicle that did not report its last node, an unknown node or no route is refused. `plant_graph.py`, `AmrCoordinator.dispatch_route`, `Vda5050Publisher.publish_route`.

- **The state of the vehicle can be published for the data lake and for OPC UA, off by default:** `HYDRA_UMC_AMR_PUBLISH_STATE=1` publishes the battery, errors, position and machine state on `hydra/bridges/amr/state` (read by the telemetry collector) and `HYDRA_UMC_AMR_PUBLISH_OPCUA=1` the same readings as typed read-only nodes on `hydra/bridges/amr/opcua`, at most once per `HYDRA_UMC_AMR_STATE_INTERVAL_S` (default 5 seconds); an unknown or stale state publishes nothing. `state_report.py`.

- **A zone interlock pauses a vehicle about to enter an occupied zone, off by default:** `HYDRA_UMC_AMR_ZONE_INTERLOCK=1` sends `startPause` when the next node of a vehicle lies in an occupied zone and `stopPause` through the gate when it is free, only to a vehicle it paused itself; an occupancy that cannot be read counts as occupied unless `HYDRA_UMC_AMR_ZONE_UNKNOWN=ignore`. `zone_interlock.py`.

- **Tests and bench script:** `tests/test_route_telemetry_interlock.py` covers the three above; `docs/BENCH_TESTS.md` lists the steps that need a real vehicle, all marked as not executed.

## [0.1.8] - The AMR bridge has an optional job entry point on hydra/bridges/amr/cmd/job (off by default) and a bench script that lists every test needing a real vehicle, all marked as not executed

- **A script for the bench:** `docs/BENCH_TESTS.md` lists the steps, the setup and the expected result of the tests that need a real vehicle; every step is marked as not executed.

- **The bridge has an entry point for jobs, off by default:** `AmrJobEntry` (`job_entry.py`) receives a job on `hydra/bridges/amr/cmd/job` through the shared intake of the SDK, like the CNC and laser bridges: a retained replay is ignored, a message that is too large, unreadable, malformed or unsigned (when signed commands are on) is refused, and a repeated idempotency key gets the stored answer instead of a second order. A new job goes to the coordinator with the cell state of this process and the state the AGV itself reported (never the claim in the job), only what the gate accepts is published as a VDA 5050 message, and the answer goes to `hydra/bridges/amr/cmd/job/result`. `HYDRA_UMC_AMR_JOB_ENTRY=1` switches it on and `open_mqtt_client(job_entry=...)` subscribes to it after every reconnect; without the switch nothing is subscribed. `tests/test_job_entry.py` covers the switch, the intake, the repeat and the gate. Not run against a real AGV or fleet manager.

## [0.1.7] - The global stop guard comes from the shared SDK

- **The guard of the global stop comes from the shared SDK:** the bridge no longer carries its own copy of `global_stop`; it imports `GlobalStopGuard`, `GlobalStopSettings` and `follow_on_connect` from `hydra_umc_sdk.global_stop`, so every bridge refuses moving commands under the same rule. The environment variables and the `[global_stop]` table are unchanged.

## [0.1.6] - A bridge that can follow the global stop of the server, a client tested against a real broker and a cap on what the observer parses

- **The bridge can follow the global stop of the server, off by default:** with `HYDRA_UMC_AMR_GLOBAL_STOP=1` it subscribes to the retained announcement on `hydra/swarm/safety/estop` (`HYDRA_UMC_AMR_GLOBAL_STOP_TOPIC` changes the topic) and, while the last message says `SAFE_STOP`, says anything but `READY` or cannot be read, every order that moves the vehicle is refused (the abort actions always go out) with the reason in the answer; stops and read-only requests keep working and only `READY` ends it. `HYDRA_UMC_AMR_GLOBAL_STOP_STRICT=1` also refuses until the first announcement has been heard. Without the switch nothing changes. `tests/test_global_stop.py` covers the guard and the refusals, `tests/test_global_stop_broker.py` runs them against a real broker on a free local port (the announcement is delivered at QoS 0, 1 and 2, a retained stop is obeyed at connect, an unreadable one fails closed).

- **The MQTT client is tested against a real broker:** `tests/test_broker_integration.py` starts a `HYDRA-UMC-MQTT-BROKER` on a free local port and covers an order published through the client, the retained state and connection of the vehicle and its last will followed by the observer, and the way back (resubscription and publishing) after the broker went down and up. It skips itself when node, `paho-mqtt` or the installed broker (`HYDRA_UMC_TEST_BROKER_DIR`, default the folder next to this one) are missing.

- **The size of what the observer parses can be capped:** `HYDRA_UMC_AMR_MAX_STATE_BYTES` (or the `max_message_bytes` argument of `Vda5050Observer`) makes the observer ignore a `state` or `connection` message larger than that, before parsing it, like any unreadable message. Unset, there is no cap, as before.

## [0.1.5] - The first MQTT connect retried as in the shared SDK and the universal README

- **The retry of the first MQTT connect is the one of the shared SDK:** the bridge no longer carries its own copy of `connect_with_retry` (the other bridges already use `hydra_umc_sdk.bridge_transport`); the name is still exported by the package and behaves the same. The VDA 5050 client itself stays here: it waits for the broker's answer, subscribes to the state topics of the AGV and has no command topic, which the shared client does not cover.
- **README in the universal layout:** the README and its seven translations follow the layout that the four families share (22 sections in a fixed order), with an architecture picture and a repository-structure picture drawn from `docs/architecture.json` and `docs/structure.json`; the CI validator checks both pictures and the file tree. Where the repository has a service or an MQTT transport, the README now says how to start it and which environment variables it reads.

- **The layout of the README is checked in the CI:** the validator runs `tools/universal_readme_check.py` and lists, as a warning, what differs from the universal layout of the README.

## [0.1.4] - A configurable hold

- **The messages are checked against the official VDA 5050 2.0.0 JSON schemas** (`order` and `instantActions`, vendored under `tests/vda5050_schemas`; the `dev` extra installs `jsonschema`). The check found that an instant action lacked `actionName`, which the official instantActions schema requires: it is now sent next to `actionType`.
- **A configurable hold.** `AmrCoordinator(abort_action=AmrCoordinator.START_PAUSE)` sends VDA 5050 `startPause` in the abort phase instead of `cancelOrder` (still the default); both are always forwarded whatever the cell state. `AmrCoordinator.abort_action=AmrCoordinator.ABORT_BOTH` sends `cancelOrder` and then `startPause` (`dispatch_all()` returns both), and `AmrCoordinator.resume()` builds `stopPause`, which is a motion: it is accepted only for a READY cell and a vehicle read as HOLDING, and refused when the state was not read. The phase table and the gate are the shared `PhaseCoordinator` of the SDK, which the UAV and droid bridges use too.
- Going home (`MOVE_TO_HOME`) goes through the same gate as every movement, with tests; the open question in the guide is closed.
- Building no longer changes the version; raising it is the explicit `bump` command (`python tools/hydra_project_tool.py bump`). The build scripts only report the version they built, and CI fails if a build script runs a bump.
- The banner follows the animated style of the ecosystem banners, with the name, the kind and the technologies of the project.
- Added `tools/hydra_project_tool.py`: the same `validate`, `test`, `version`, `status` and `bump` commands in every repository. The checks run with `HYDRA_UMC_CI=1` and fail if the version changes; only `bump` changes it.
- The SDK is now fetched at a release tag instead of the main branch, so a change of the SDK cannot break this repository by itself.
- The SDK is pinned to 0.3.6, whose gate refuses a productive order when the bridge did not read the state of its vehicle. `AmrCoordinator.dispatch()` is always given the state the AGV reported (`Vda5050Observer.machine_state()`); without it the order is refused. The claim written in the job message is no longer trusted, and the tests now pass the observed state explicitly and check the refusal when there is none.
- Successful incremental build: synchronized package metadata and `hydra-umc.project.json`.

## [0.1.3]

- Successful incremental build: synchronized package metadata and `hydra-umc.project.json`.
- The licence is written as GPL-3.0-or-later in every header and in the package metadata.

## [0.1.2] - Maturity lowered to functional

- Maturity is functional: the code, tests and documentation are in place, but nothing here has been verified on real hardware yet, so the manifest no longer claims the established level.

## [0.1.1] - VDA 5050 names on the wire, a client the broker accepts and an observer that listens

- **The cancel reaches the AGV.** VDA 5050 action types are case-sensitive: the internal `CANCEL_ORDER` / `PICK_LOAD` / `DROP_LOAD` now go out as `cancelOrder` / `pick` / `drop` (`AmrCoordinator.VDA_ACTION_TYPES`). Before, `CANCEL_ORDER` went out as it is, which an AGV does not recognize as a cancel, and the emulator hid it by accepting both spellings (it now accepts only the action types VDA 5050 predefines). A movement is only its destination node: `MOVE_TO_*` were never VDA 5050 action types and are no longer put on the node.
- **A client the broker accepts.** `open_mqtt_client()` takes a `client_id` (default `hydra-umc-bridge-amr`; the broker authenticates a credential by the prefix of the client id and the old client had none), uses callback API version 2 (the optional dependency is `paho-mqtt>=2.1,<3`), sets `reconnect_delay_set`, and waits for the broker's answer: a refused login, or no answer within `connack_timeout_seconds`, is an error at start instead of a client whose every publish failed with `rc=4`. A TLS failure is no longer retried.
- **`Vda5050Observer`** listens to the AGV's `state` and `connection` topics (subscribed again after each reconnect) and gives the gate the machine state the vehicle reports: OFFLINE when nothing was heard, the connection is not ONLINE, the state is stale or the AGV is not in AUTOMATIC mode; SAFE_STOP for an emergency stop; FAULT for a field violation or a FATAL error; HOLDING when paused; RUNNING while driving or with nodes or actions left; otherwise IDLE. Before, the bridge only published and could only believe the state a requester wrote in the job.
- **Unique ids.** `actionId` and `nodeId` carry the per-run token the `orderId` already had; a restarted bridge could repeat them, and the AGV correlates its action states by `actionId`.
- **Valid JSON.** A coordinate that overflows while being transformed, or any non-finite number, is refused instead of being sent as `Infinity` (`allow_nan=False`); `FrameTransform` accepts optional `bounds` for the area an AGV may be sent to.
- **Headers.** `header_id` and `timestamp_iso` may be left out (`None`): the publisher counts per topic and stamps UTC with milliseconds; given ones are validated (a non-negative integer, an ISO 8601 UTC timestamp).
- **Documentation.** The README and the guide no longer claim a name that was not on the wire, mention Bluetooth, say the VDA 5050 publisher is missing or draw a path to the server that does not exist; the emulator says what it does not check; `LICENSE` carries the full GPL-3.0-or-later text.
- Not run against a real AGV, fleet manager or broker. A VDA 5050 order should start at the node the AGV stands on, followed by an edge and the destination; that route (it needs the AGV's reported position and the plant graph), validation against the official JSON schemas, pause and resume actions and the dedup of repeated jobs are not built, so a real AGV is expected to refuse these single-destination-node orders. The broker's ACL must also allow this credential on the `vda5050/...` topics.
- 25 new tests (83 in total); an unused import in the CI validator removed.

## [0.1.0] - Connects to a broker that demands credentials: user, password and TLS from the environment

- The MQTT client now takes its credentials and TLS from the environment of the service (`HYDRA_MQTT_USERNAME`, `HYDRA_MQTT_PASSWORD` or `HYDRA_MQTT_PASSWORD_FILE`, `HYDRA_MQTT_TLS_CA`) through `hydra_umc_sdk.mqtt_connection`, so it can reach a production HYDRA-UMC-MQTT-BROKER, which refuses anonymous clients and evaluates its ACL for the identity of the credential.
- An explicit `username`/`password` argument still wins, and a password without a user name is refused.
- The client ID must start with the `clientIdPrefix` of the bridge's credential.
- New `tests/test_mqtt_environment.py` (a fake paho client, so it runs without paho-mqtt) proves that the environment credentials and the CA reach the client, that the explicit ones win, that nothing set is an anonymous plain connection, and that a lonely password is refused.

## [0.0.9] - The gate can use the machine state the fleet reports, and VDA 5050 order ids no longer repeat after a restart

- **Observed machine state.** `AmrCoordinator.dispatch()` takes the state the fleet manager reported for the vehicle as an optional argument; when it is given it replaces the `machine_state` a requester wrote in the job (a message anybody on the broker may publish) in the shared gate. Without it the claim is still used.
- **Order ids.** VDA 5050 refuses a new order that reuses the `orderId` of an earlier one with `orderUpdateId` 0, and the order id was made from the header id alone, which starts again after a restart. `Vda5050Publisher` now adds a random token of its own to it (one per publisher), and a caller may name the order with `order_id`.
- Six new tests (tests/test_observed_and_order_ids.py).

## [0.0.8] - Explicit AMR state table and a simulated AMR

- **Explicit order-state table and a simulated AMR** (`simulated_amr.py`):
  `TRANSITIONS` states which order action is legal from which AMR state
  (`IDLE`, `MOVING`, `LOADED_WAITING`, `UNLOADING`); a step that is not a
  legal move from the current state is refused and leaves the state
  untouched. `CANCEL_ORDER` is legal from every state and always ends in
  `IDLE`. `SimulatedAmr` follows the table with pure bookkeeping - it
  imports no transport and cannot move anything real - so a whole job,
  including stop and recovery, can be rehearsed before a vehicle is
  connected. A dispatch the coordinator already refused never changes
  state. Six new tests (48 in total).
- Tidied a comment in `coordinator.py` that had lost its first words.

## [0.0.7] - A protocol-faithful VDA 5050 2.0.0 AGV emulator, not a record-only fake

Until now the only MQTT double here was `FakeMqttClient` - it records
`(topic, payload)` and never inspects either. New
`tests/vda5050_emulator.py` is a real `MqttPublisher`-seam AGV that, on
every `publish()`: splits the real
`{interfaceName}/{majorVersion}/{manufacturer}/{serialNumber}/{channel}`
topic and rejects one addressed to a different AGV; validates the JSON
body against the real VDA 5050 2.0.0 order/instantActions schema shape
(the required header with a strictly-increasing integer `headerId`; for
`order` - `orderId`/`orderUpdateId`/`nodes`/`edges`, each node's
`nodeId`/`sequenceId`/`released`, a `nodePosition` carrying `x` AND `y`
AND `mapId` when present, every action's `actionId`/`actionType`/
`blockingType` in {NONE,SOFT,SINGLE,HARD}; for `instantActions` - a
non-empty `actions` list); then executes it - an accepted order becomes
the active order whose single node action goes WAITING -> RUNNING -> 
FINISHED on `step()`, and a `CANCEL_ORDER` instant action preempts it
(running action -> FAILED, order dropped, `driving` -> False) exactly
like real `cancelOrder` on the instantActions topic. `set_estop()`,
`set_field_violation()`, `set_operating_mode()` drive the physical side;
`emit_state()` returns a real VDA 5050 `state` message with
`safetyState`/`operatingMode`/`batteryState`/`actionStates`. New
`tests/test_vda5050_emulator.py` runs this bridge's real
`AmrCoordinator.dispatch()` + `Vda5050Publisher.publish()` end to end
against it (8 tests). 42 tests total.

## [0.0.6] - The SDK's own real phase-construction rejection reached this bridge's test suite

A second, closer review found this bridge's own
`test_unknown_sdk_phase_fails_closed_instead_of_guessing_an_action` still
constructed a `BridgeJob` directly with a raw `"SOME_FUTURE_PHASE"`
string - HYDRA-UMC-SDK's own real fix now rejects that AT
CONSTRUCTION TIME, so the test never even reached the coordinator's own
assertion. Split in two, same as HYDRA-UMC-BRIDGE-UAV's own
already-updated test: a new
`test_constructing_a_bridge_job_with_an_unknown_phase_is_refused_by_the_sdk_itself`
proves the SDK's own real rejection, and the original test now uses a
minimal explicit double (`SimpleNamespace(phase=...)`) to keep proving
`AmrCoordinator.dispatch()`'s own defensive `_phase_actions.get(...)`
fallback still fails closed - real defense-in-depth, not weakened to let
the old construction succeed again.

## [0.0.5] - Real publish-result rc check and a real map identity

- **Fixed a real, silently-swallowed publish failure:**
  `Vda5050Publisher.publish()` ignored the return value of
  `client.publish()` entirely and always reported `published=True`
  unless an `OSError` was raised - but paho-mqtt's own real
  `Client.publish()` does NOT raise when there's no live connection, it
  returns an `MQTTMessageInfo` whose `.rc` field (`0` on success,
  `MQTT_ERR_NO_CONN == 4` with no connection, among other real result
  codes) is the only signal. A disconnected client previously reported a
  dispatch as delivered while silently discarding it. Fixed: `rc` is
  now checked (read defensively via `getattr`), and a successful publish
  is now reported honestly as "queued for MQTT delivery" rather than
  implying AGV acceptance - a real order-ACK/state-topic correlation is
  separate, larger future work, not folded into this fix.
- **Fixed a missing required map identity:** a real VDA 5050 2.0.0
  `<nodePosition>` requires `x`, `y` AND `mapId` together
  (github.com/VDA5050/VDA5050/blob/2.0.0/json_schemas/order.schema) -
  this bridge had no concept of a map at all, so its emitted order could
  never be spec-compliant regardless of how correct the x/y transform
  itself was. `FrameTransform` gained a required (no default) `map_id`
  field - a real map identity must come from that AMR's own validated
  site-survey/fleet profile, never invented just to fill the field - now
  threaded through `AmrDispatch.map_id` and emitted as `nodePosition.mapId`.
  The publisher refuses to publish a movement dispatch missing a real
  `map_id` rather than emit a spec-invalid message.
- 6 new tests across `test_coordinator.py`/`test_mqtt_transport.py`
  (33 total, up from 29) - explicit regressions for both findings,
  including a disconnected-client (`rc=4`) probe and a movement dispatch
  missing `map_id`.

## [0.0.4] - Real VDA 5050 MQTT publisher (pre-real: connected, not simulated)

- **`mqtt_transport.py`** (new) - this bridge's first real transport:
  `Vda5050Publisher.publish()` sends an already-gated `AmrDispatch` as a
  real, spec-shaped VDA 5050 MQTT message. Real topic template
  (`{interfaceName}/{majorVersion}/{manufacturer}/{serialNumber}/{topic}`,
  researched against
  [github.com/VDA5050/VDA5050](https://github.com/VDA5050/VDA5050/blob/main/VDA5050_EN.md)
  section 4.2). A real `order` message describes exactly ONE destination
  node (this bridge's own resolved `local_x`/`local_y`) with the action
  attached and an empty edge list - a real, valid VDA 5050 shape for "go
  here and do this", not a multi-waypoint route this bridge was never
  meant to plan. A real `instantActions` message carries the action
  directly with `blockingType: "HARD"`. Only a dispatch the shared SDK gate
  already accepted is ever published - a rejected `AmrDispatch` never
  reaches the network. `open_mqtt_client()` is the one place `paho-mqtt`
  (new optional `[mqtt]` extra) is imported, lazily, degrading to a clear
  `RuntimeError` instead of a bare `ImportError` when it isn't installed.
- 9 new regression tests against an in-memory fake MQTT client (no real
  broker needed) - 25/25 tests passing.

## [0.0.3] - Real VDA 5050 order/instantActions channel split

- **`coordinator.py`** - `CANCEL_ORDER` now reports on the real, separate
  VDA 5050 `instantActions` channel instead of the `order` channel every
  other action uses. Researched against the
  [official VDA 5050 JSON schemas](https://github.com/VDA5050/VDA5050/tree/main/json_schemas):
  the real spec publishes 8 topics, 2 of which carry actions - `order`
  (a node/edge route with actions embedded, queued) and `instantActions`
  (immediate, bypasses the order queue - the spec's own real, documented
  examples are `cancelOrder`, `startPause`, `stopPause`, `stateRequest`,
  `factsheetRequest`). Modeling `cancelOrder` as a queued order action
  was real but not real wire-compatible: a fleet manager expecting it on
  `instantActions` would never see it published to `order` instead.
- `AmrDispatch` gained a `channel` field (`"order"` | `"instantActions"`),
  `AmrOrderPlan` gained a separate `instant_actions` tuple/dict key
  alongside the existing `actions` one - schema bumped `1.0` -> `1.1`
  since the plan's own output shape changed.
- 3 new regression tests (channel split on `order_plan()`, `channel` on
  a movement dispatch, `channel` on a `CANCEL_ORDER` dispatch) -
  17/17 tests passing.

## [0.0.2] - Finite coordinate-frame gate

- **`coordinator.py`** - AMR frame origins, heading and movement targets now
  require finite values. `NaN`/infinite coordinates are rejected before an
  order plan can carry a non-physical local target to a future transport.
- Added frame and dispatch regression tests for the fail-closed path.
- 14/14 tests passing.

## [0.0.1]

- Added a dependency-free AMR/AGV coordination core (`AmrCoordinator`)
  and a real, hand-checkable 2D rigid-body coordinate transform
  (`FrameTransform`) mapping the factory's shared coordinate frame into
  a specific AMR's own local frame - verified with identity, pure
  translation, a 90-degree heading case and a real round-trip test.
- A minimal, VDA-5050-inspired order-action vocabulary (`MOVE_TO_STAGING`/
  `PICK_LOAD`/`MOVE_TO_DESTINATION`/`DROP_LOAD`/`MOVE_TO_HOME`/
  `CANCEL_ORDER`), each gated through the shared `HYDRA-UMC-SDK` safety
  contract before being forwarded.
- Added non-mutating build-test scripts and CI SDK checkout, matching
  the rest of the External Automation / Mobile Bridges family.
- Standardized README in all 7 ecosystem languages (English, Spanish,
  French, Italian, German, Simplified Chinese, Japanese), project banner
  and manifest to match the ecosystem's established-project structure.
- No real fleet-manager REST/WebSocket adapter or physical AMR
  validated yet - this is a plan-only coordination boundary.

## Earlier history

### Maturity raised to established

- **`open_mqtt_client()`'s initial MQTT connect now retries with backoff**
  (`connect_with_retry()`, new) - this bridge used to fail outright if
  called before HYDRA-UMC-MQTT-BROKER was listening yet, a real race
  between two independent systemd units with no ordering guarantee
  across a reboot. Only `OSError` (what an unreachable broker actually
  raises) is retried; anything else surfaces immediately as a real bug.
  Once connected, paho-mqtt's own `loop_start()` background thread
  already handles a later mid-session drop on its own - only the first
  connect needed this.
- **`hydra-umc.project.json`** - `maturity` raised from `functional` to
  `established`, matching the real substance already shipped in 0.0.4
  (real, gated coordination logic plus a real VDA 5050 MQTT publisher,
  lazily imported, same rigor and scope as sibling bridges already
  marked `established` - e.g. HYDRA-UMC-BRIDGE-CNC). Metadata-only, no
  code change, no version bump.
