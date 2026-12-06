# Button Actions — project guide

## Agent instruction files

`AGENTS.md` (this file) is the single source of truth for every coding agent.
`CLAUDE.md` (`@AGENTS.md`) and `.github/copilot-instructions.md` are one-line
pointers to it — keep them that way and write any new rule or correction
here, never in the pointer files.

## What this is

A Home Assistant **custom integration** (HACS-compatible), domain `button_actions`.
It converts ON/OFF state changes of a trigger entity into **button gestures**
(👆 single click, ✌️ double click, ⏱️ long press) and runs configured actions
and/or fires events — replacing brittle per-gesture automations.

Motivating setup: a **Shelly Mini Gen 4** wired to a physical wall switch that
should "toggle" some lights (e.g. Tapo strips), reused across many rooms.

## Core model

A click = **number of ON/OFF transitions within a time window**, not a state.

| `mode`      | one press is…             | single | double |
|-------------|---------------------------|--------|--------|
| `momentary` | `OFF→ON→OFF` (returns)     | 2 transitions | 4 |
| `toggle`    | `OFF→ON` (state holds)     | 1 transition  | 2 |

- **Window**: start on first transition, collect for `click_window` ms, classify.
- **"Don't wait" optimization**: only wait for gestures that are *active*
  (have an action, or `fire_events` is on). If only single is active it fires
  immediately; if long press isn't active its timer is never armed.
- **Long press**: held longer than `long_press_time`; fires immediately and
  cancels click detection. **Only works in `momentary` mode** — in `toggle`
  mode the state just holds, so it's disabled there (a single press would look
  like an endless hold).

## Architecture (`custom_components/button_actions/`)

- `gesture.py` — `GestureDetector`: a **pure**, HA-free state machine. Timers and
  dispatch are injected as callables so it's unit-testable with a fake clock.
  This is where transition→gesture logic lives. Keep it HA-import-free.
- `controller.py` — `ButtonActionController`: subscribes to the trigger entity's
  state changes, filters real transitions, drives the detector, runs actions
  (via `homeassistant.helpers.script.Script`) and fires events.
- `config_flow.py` — UI config + options flow. A **menu** chooses between
  **Guided** (fields + per-gesture target picker) and **YAML** (whole mapping as
  one object). Both validate through `MAPPING_SCHEMA`.
- `schema.py` — `MAPPING_SCHEMA` (shared by YAML setup and the config flow) and
  `mapping_title()` (the emoji entry-title summary). `mapping_title(mapping, hass)`
  renders `{name} 🔘 [ {trigger} ] ⇒ {emoji} {targets} · …` (⇒ after the trigger,
  `·` between gesture actions), where the trigger and each
  action target show their entity **friendly name** (resolved via `hass.states`),
  falling back to the raw entity id when `hass` is omitted or the entity isn't
  loaded yet. Because of that fallback, `__init__.py` refreshes titles for **all**
  domain entries (including **disabled** ones, which never run
  `async_setup_entry`) from `async_setup`, deferred to `EVENT_HOMEASSISTANT_STARTED`
  at cold start (entities aren't loaded during setup) or immediately if already
  running. `async_setup_entry` additionally refreshes its own entry when added
  or reloaded mid-session. `name_from_title()` is the inverse of the title head:
  HA's "edit name" dialog edits the whole title, so when a user renames an entry
  the update listener reinterprets what they typed as the configured `name`
  (`CONF_NAME`) and regenerates the full decorated title from it.
- `__init__.py` — YAML setup (list under `button_actions:`), `button_actions.reload`
  service, and config-entry lifecycle. Refreshes each entry's title on setup.
- `const.py` — keys, defaults, gesture constants, event name.
- `brand/` — icon assets (`icon.png` 256, `icon@2x.png` 512, + `dark_` variants).
  HACS requires `brand/icon.png` **inside the integration dir** (here).

## Configuration

```yaml
button_actions:
  - name: Laurentiu
    trigger_entity: switch.shelly_laurentiu_input
    mode: momentary            # momentary | toggle
    click_window: 600           # ms
    long_press_time: 1200       # ms (momentary only)
    fire_events: true           # also fire button_actions_gesture
    physical_only: false        # ignore HA-initiated changes (see below)
    single_click_action: [...]  # standard HA action sequence
    double_click_action: [...]
    long_press_action: [...]
    single_click_delay: 300     # optional sleep (ms) between actions, per gesture
                                # (double_click_delay / long_press_delay too)
    double_click_behavior: group  # optional: toggle (default) | follow_first | group
                                # (single_click_behavior / long_press_behavior too)
```

UI mirrors this; the guided form maps a target picker to a `homeassistant.toggle`
action. Events: `button_actions_gesture` with `{entity_id, gesture, name}`.

## Non-obvious rules / gotchas (learned the hard way)

- **Normalize actions before `Script`**: run `cv.SCRIPT_SCHEMA(sequence)` before
  constructing `Script`, or it raises `KeyError: 'service_template'`. YAML is
  pre-validated; UI/legacy data may be raw.
- **Timer callbacks must be `@callback`**: `async_call_later` runs a plain
  function in a worker thread → `hass.bus.async_fire`/script run off-loop and
  trip thread-safety. The fired action is wrapped in `@callback`.
- **Ignore startup/availability changes**: only count a transition when there's
  a valid prior on/off state (`old_on is not None`). Otherwise the restore on
  HA restart (`unknown → on/off`) fires a spurious click.
- **`physical_only`**: when set, ignore changes whose context has a `user_id` or
  `parent_id` (HA user/automation) — only genuine device presses count.
- **Guided form action removal**: when a gesture's target picker is empty, keep
  the existing action **only if it's not a simple toggle** (scenes/scripts the
  picker can't show). A cleared toggle is removed.
- **Long press only in `momentary`** (see Core model).
- **Automations are run, not toggled**: the target picker / simple YAML emits
  `homeassistant.toggle`, which on an `automation.*` entity flips its *enabled*
  state. `schema.expand_run_targets()` (applied in `controller.py` before
  `cv.SCRIPT_SCHEMA`) splits automation entities out of a toggle step into an
  `automation.trigger` step so a press *runs* the automation. Non-toggle steps,
  device/area targets, and other domains pass through untouched.

- **Sleep between actions** (`*_delay`): `schema.delay_spec` normalizes to an
  `int` (one number = gap *between* actions; first runs instantly) or a
  `list[int]` (comma list = sleep *before* each action, cycling). The stored
  action stays a single toggle (so the picker round-trips); `schema.apply_delays`
  (in `controller.py`, after `expand_run_targets`) splits toggle /
  `automation.trigger` steps into one step per target and inserts `delay`
  steps at runtime. With a delay set the `Script` runs in `restart` mode so a
  re-press mid-sequence starts over. Empty/0 leaves the sequence untouched.

- **Toggle behavior** (`*_behavior`): `toggle` (default, key omitted) flips each
  target; `follow_first` (first target on → all off, else all on) and `group`
  (any on → all off, else all on) depend on the targets' state, so those
  gestures get **no prebuilt `Script`**: `controller._run_dynamic` builds the
  sequence on every press — `_expand_targets` (device/area → entities via the
  registries; skips the trigger entity, automations, hidden/config/diagnostic
  entities) → `schema.resolve_toggle_behavior` (pure; emits
  `homeassistant.turn_on/turn_off` only for entities not already in the wanted
  state, so skipped targets also cost no sleep) → `apply_delays` →
  `cv.SCRIPT_SCHEMA`. A re-press stops the previous run and re-evaluates. The
  stored action stays a single toggle (picker round-trips); the guided form
  shows the behavior as a dropdown before each target picker.

## Development

- Pure-logic tests (no HA needed):
  ```bash
  python -m venv .venv && .venv/bin/pip install pytest
  .venv/bin/python -m pytest tests/ -q
  ```
  `tests/test_gesture.py` drives `GestureDetector` with a fake scheduler; add a
  case here for any timing/classification change.
- CI (`.github/workflows/validate.yml`): hassfest + HACS validation + pytest.
- Bump `manifest.json` `version` for releases; HACS installs from the default
  branch (`master`). README images must use absolute `raw.githubusercontent.com`
  URLs (HACS doesn't resolve relative paths).

## Conventions

- Match existing async/HA patterns; keep `gesture.py` free of HA imports.
- Keep YAML and UI behavior identical — both go through `MAPPING_SCHEMA`.
- Update `tests/` and this guide when behavior changes.
