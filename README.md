<img src="https://raw.githubusercontent.com/nmatei/ha-button-actions/master/custom_components/button_actions/brand/icon.png" alt="Button Actions" width="96" align="left" hspace="12"/>

# Button Actions

A Home Assistant custom integration (HACS-compatible) that turns ON/OFF state
changes of any entity into **button gestures** — 👆 single click, ✌️ double
click, ⏱️ long press — and maps each gesture to actions and/or events.

Use it to **enhance plain light triggers**: a single wall switch or button can do
far more than just turn a light on and off. Get a second and third action for
free — single click toggles the lights, double click sets a scene or dims them,
long press turns everything off — all from hardware you already have, without
adding extra switches. It centralizes the messy timing logic in **one place**,
so you define each trigger once instead of scattering fragile per-gesture
automations across your config.

<br clear="left"/>

It is built for setups like a **Shelly Mini Gen 4** wired to a physical wall
switch that should "toggle" some lights (e.g. Tapo LED strips). Instead of
writing two brittle automations per gesture (one for `off-on`, one for `on-off`,
with `delay` + state-condition hacks), you describe each trigger **once** — in
YAML or in the UI.

## ⚙️ How it works

A click is not a state — it's a number of **ON/OFF transitions within a time
window**:

| Input mode  | One press is…              | 👆 Single click | ✌️ Double click |
|-------------|----------------------------|-----------------|-----------------|
| `momentary` | `OFF→ON→OFF` (pulses back)  | 2 transitions   | 4 transitions   |
| `toggle`    | `OFF→ON` (state holds)      | 1 transition    | 2 transitions   |

The detector only ever waits for gestures you actually configured (the
**"don't wait"** optimization):

- If only a single-click action is set, it fires **immediately** on the press —
  no waiting for a possible double.
- If no long-press action is set, the long-press timer is never armed.

⏱️ Long press fires the moment the hold exceeds `long_press_time` and cancels
click detection. It only works in `momentary` mode (the input must return to
rest); in `toggle` mode the state just holds, so long press is disabled there.

## 📥 Installation

### HACS (custom repository)

> Requires [HACS](https://hacs.xyz). The repo must be on GitHub (HACS installs
> from a Git URL).

1. Home Assistant → **HACS**.
2. **⋮** (top-right) → **Custom repositories**.
3. **Repository:** `https://github.com/nmatei/ha-button-actions`
   · **Type:** **Integration** → **Add**.
4. Back in HACS, search **Button Actions** → open it → **Download**.
5. **Restart Home Assistant** (Settings → System → Restart).

## 🛠️ Configuration

You can configure mappings via the **UI** or **YAML** (mix freely).

### UI (Settings → Devices & Services → + Add Integration → Button Actions)

A menu of buttons lets you pick how to enter the mapping (switch any time with
the dialog's back arrow):

- **Guided** — fields for trigger entity, mode, timeouts, fire-events, and a
  light/target picker per gesture (👆 / ✌️ / ⏱️). Best for simple "toggle these
  lights" mappings.
- **YAML** — the whole mapping as one YAML object (same shape as below), for
  scenes/scripts/templates, or to paste/copy/tweak it in one place.

Use **Configure** on an existing entry to edit it the same way (prefilled with
the current config; the trigger entity can be changed too). Each entry in the
list shows an emoji summary of what it does, using the **friendly names** of the
trigger and target entities (falling back to the raw entity id when a name can't
be resolved), e.g.:

```
Laurentiu 🔘 [ Shelly Laurentiu Input ] ⇒ 👆 Tapo Strip 1, Tapo Strip 2 · ✌️ Movie
```

The summary is `{name} 🔘 [ {trigger} ] ⇒ {gesture} {targets} · {gesture} {targets}`
— the ⇒ reads as "trigger ⇒ its actions", and `·` separates the gesture actions.
It refreshes on
setup/reload (and once Home Assistant has fully started, so target names
resolve). Using **⋮ → Rename** on an entry edits the `name` part only — whatever
you type becomes the mapping's `name` and the full summary is regenerated from
it. (The rename dialog pre-fills with the current full title; just replace the
name, or use **Configure → Guided**, which has a dedicated Name field.)

### YAML (`configuration.yaml`)

```yaml
button_actions:
  - name: Laurentiu
    trigger_entity: switch.shelly_laurentiu_input
    mode: momentary            # momentary | toggle
    click_window: 600          # ms, default 600
    long_press_time: 1200      # ms, default 1200 (only armed if long press configured)
    fire_events: true          # also fire button_actions_gesture events

    single_click_action:       # any standard HA action sequence (optional)
      - service: light.toggle
        target:
          entity_id:
            - light.tapo_strip_1
            - light.tapo_strip_2
    single_click_delay: 300    # optional ms sleep between actions (see below)
    single_click_behavior: group  # optional: toggle | follow_first | group (see below)
    double_click_action:       # optional
      - service: scene.turn_on
        target: { entity_id: scene.movie }
    long_press_action: []      # optional
```

Copy the block for each trigger (you can have several per room) and change the
entity ids. A full example with multiple triggers and event automations is in
[examples/button_actions.yaml](examples/button_actions.yaml).

After editing YAML, call the **`button_actions.reload`** service (Developer
Tools → Actions) — no restart needed.

### 🎛️ Options

| Option | Default | Description |
|--------|---------|-------------|
| `trigger_entity` | — | The `switch` / `binary_sensor` / etc. to watch (required) |
| `name` | trigger entity | Label used in logs and events |
| `mode` | `momentary` | `momentary` (2 transitions/press) or `toggle` (1/press) |
| `transitions_per_click` | by mode | Advanced override of transitions per press |
| `click_window` | `600` | ms to collect transitions after the first one |
| `long_press_time` | `1200` | ms hold to trigger long press |
| `fire_events` | `false` | Also fire `button_actions_gesture` events |
| `physical_only` | `false` | Only react to physical presses; ignore changes triggered by a Home Assistant user or automation/script |
| `single_click_action` / `double_click_action` / `long_press_action` | — | Action sequences to run |
| `single_click_delay` / `double_click_delay` / `long_press_delay` | `0` | Sleep (ms) between that gesture's actions — each toggled target runs one by one. One number (`300`) = first action instantly, then 300 ms between each. A list (`"0,200,400"`) = sleep before the 1st, 2nd, 3rd action…, cycling from the start when there are more actions. Pressing again mid-sequence restarts it |
| `single_click_behavior` / `double_click_behavior` / `long_press_behavior` | `toggle` | How that gesture's toggled targets are switched. `toggle` = each one flips on its own. `follow_first` = the first target decides: it's on → all off, otherwise all on. `group` = any target on → all off, otherwise all on. With `follow_first` / `group` the state is read when you press, targets already in the wanted state are skipped (no command, no sleep), and device/area targets are resolved to their entities |

## 📡 Events

With `fire_events: true`, each gesture fires a `button_actions_gesture` event:

```yaml
event_type: button_actions_gesture
data:
  entity_id: switch.shelly_laurentiu_input
  gesture: double_click        # single_click | double_click | long_press
  name: Laurentiu
```

Wire custom behavior with a single automation per device:

```yaml
automation:
  - alias: Laurentiu double click → movie scene
    trigger:
      - platform: event
        event_type: button_actions_gesture
        event_data:
          entity_id: switch.shelly_laurentiu_input
          gesture: double_click
    action:
      - service: scene.turn_on
        target: { entity_id: scene.laurentiu_movie }
```

## 🧪 Development / testing

The gesture state machine is pure Python (no HA import) and unit-tested:

```bash
python -m venv .venv && .venv/bin/pip install pytest
.venv/bin/python -m pytest tests/ -v
```

CI runs hassfest, HACS validation, and these tests
([.github/workflows/validate.yml](.github/workflows/validate.yml)).
