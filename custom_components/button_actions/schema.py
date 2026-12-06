"""Shared voluptuous schema for a single Button Actions mapping.

Used both by YAML setup (a list of mappings) and by the UI config flow (a
single mapping pasted/edited as YAML), so both paths validate identically.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import voluptuous as vol

from homeassistant.helpers import config_validation as cv

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

from .const import (
    BEHAVIOR_FOLLOW_FIRST,
    BEHAVIOR_GROUP,
    BEHAVIORS,
    CONF_CLICK_WINDOW,
    CONF_DOUBLE_CLICK_ACTION,
    CONF_DOUBLE_CLICK_BEHAVIOR,
    CONF_DOUBLE_CLICK_DELAY,
    CONF_FIRE_EVENTS,
    CONF_LONG_PRESS_ACTION,
    CONF_LONG_PRESS_BEHAVIOR,
    CONF_LONG_PRESS_DELAY,
    CONF_LONG_PRESS_TIME,
    CONF_MODE,
    CONF_NAME,
    CONF_PHYSICAL_ONLY,
    CONF_SINGLE_CLICK_ACTION,
    CONF_SINGLE_CLICK_BEHAVIOR,
    CONF_SINGLE_CLICK_DELAY,
    CONF_TRANSITIONS_PER_CLICK,
    CONF_TRIGGER_ENTITY,
    DEFAULT_CLICK_WINDOW,
    DEFAULT_FIRE_EVENTS,
    DEFAULT_LONG_PRESS_TIME,
    DEFAULT_MODE,
    DEFAULT_PHYSICAL_ONLY,
    MODES,
)


def delay_spec(value: object) -> "int | list[int] | None":
    """Validate a gesture's sleep setting (ms).

    A single number (``300`` / ``"300"``) stays an ``int``; a comma string
    (``"100, 200"``) or a list becomes a ``list[int]``. Empty means no delay.
    """
    if value is None or value == "":
        return None
    single = not isinstance(value, (list, tuple)) and not (
        isinstance(value, str) and "," in value
    )
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",") if part.strip()]
    elif not isinstance(value, (list, tuple)):
        value = [value]
    delays: list[int] = []
    for part in value:
        if isinstance(part, bool):
            raise vol.Invalid(f"Invalid delay: {part!r}")
        try:
            number = int(part)
        except (TypeError, ValueError) as err:
            raise vol.Invalid(f"Invalid delay: {part!r}") from err
        if number < 0:
            raise vol.Invalid(f"Delay can't be negative: {number}")
        delays.append(number)
    if not delays:
        return None
    return delays[0] if single else delays


MAPPING_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_NAME): cv.string,
        vol.Required(CONF_TRIGGER_ENTITY): cv.entity_id,
        vol.Optional(CONF_MODE, default=DEFAULT_MODE): vol.In(MODES),
        vol.Optional(CONF_TRANSITIONS_PER_CLICK): cv.positive_int,
        vol.Optional(CONF_CLICK_WINDOW, default=DEFAULT_CLICK_WINDOW): cv.positive_int,
        vol.Optional(
            CONF_LONG_PRESS_TIME, default=DEFAULT_LONG_PRESS_TIME
        ): cv.positive_int,
        vol.Optional(CONF_FIRE_EVENTS, default=DEFAULT_FIRE_EVENTS): cv.boolean,
        vol.Optional(CONF_PHYSICAL_ONLY, default=DEFAULT_PHYSICAL_ONLY): cv.boolean,
        vol.Optional(CONF_SINGLE_CLICK_ACTION): cv.SCRIPT_SCHEMA,
        vol.Optional(CONF_DOUBLE_CLICK_ACTION): cv.SCRIPT_SCHEMA,
        vol.Optional(CONF_LONG_PRESS_ACTION): cv.SCRIPT_SCHEMA,
        vol.Optional(CONF_SINGLE_CLICK_DELAY): delay_spec,
        vol.Optional(CONF_DOUBLE_CLICK_DELAY): delay_spec,
        vol.Optional(CONF_LONG_PRESS_DELAY): delay_spec,
        vol.Optional(CONF_SINGLE_CLICK_BEHAVIOR): vol.In(BEHAVIORS),
        vol.Optional(CONF_DOUBLE_CLICK_BEHAVIOR): vol.In(BEHAVIORS),
        vol.Optional(CONF_LONG_PRESS_BEHAVIOR): vol.In(BEHAVIORS),
    }
)

_TOGGLE_SERVICES = ("homeassistant.toggle", "light.toggle", "switch.toggle")


def expand_run_targets(sequence: object) -> object:
    """Rewrite toggle steps so ``automation`` targets are *run*, not toggled.

    The guided target picker (and simple YAML) maps every target to
    ``homeassistant.toggle``, which is right for a light or switch. But an
    automation has no on/off state to flip in the useful sense: toggling it
    switches its *enabled* status instead of executing it. So we split any
    ``automation.*`` entity out of a toggle step into a dedicated
    ``automation.trigger`` step (running it on press), leaving the other targets
    on the original toggle. Non-toggle steps and non-entity targets (device/area)
    pass through untouched, so this is safe to apply to any sequence.
    """
    if not isinstance(sequence, list):
        return sequence
    expanded: list = []
    for step in sequence:
        target = step.get("target") if isinstance(step, dict) else None
        service = (
            step.get("service") or step.get("action") if isinstance(step, dict) else None
        )
        if service not in _TOGGLE_SERVICES or not isinstance(target, dict):
            expanded.append(step)
            continue
        entities = target.get("entity_id")
        if isinstance(entities, str):
            entities = [entities]
        automations = [e for e in entities or () if str(e).startswith("automation.")]
        if not automations:
            expanded.append(step)
            continue
        others = [e for e in entities if not str(e).startswith("automation.")]
        # Keep non-automation entities (and any device/area targets) toggling;
        # drop the toggle step entirely if automations were its only target.
        keep_target = {k: v for k, v in target.items() if k != "entity_id"}
        if others:
            keep_target["entity_id"] = others
        if keep_target:
            expanded.append({**step, "target": keep_target})
        expanded.append(
            {"service": "automation.trigger", "target": {"entity_id": automations}}
        )
    return expanded


def delay_for(spec: "int | list[int]", index: int) -> int:
    """Sleep (ms) before the action at ``index``.

    A single number ``N`` is the gap *between* actions: the first runs
    instantly, then ``N`` before each next one. A list gives the sleep before
    each action in turn (first entry before the first action) and cycles.
    """
    if isinstance(spec, list):
        return spec[index % len(spec)] if spec else 0
    return 0 if index == 0 else int(spec)


_TURN_ON = "homeassistant.turn_on"
_TURN_OFF = "homeassistant.turn_off"


def resolve_toggle_behavior(
    sequence: object,
    behavior: "str | None",
    is_on: "Callable[[str], bool | None]",
) -> object:
    """Turn toggle steps into a coordinated on/off, per the gesture's behavior.

    ``is_on(entity_id)`` reports the entity's *current* state: ``True`` / ``False``,
    or ``None`` when it has no usable on/off state (unavailable, unknown, missing).
    For every toggle step the direction is decided once for all its entities:

    * ``follow_first`` — the first entity with a known state decides: it's on →
      everything goes off, otherwise everything goes on.
    * ``group`` — any entity on → everything goes off, otherwise everything on.

    The step is then replaced by a ``homeassistant.turn_on`` / ``turn_off`` on
    only the entities that aren't already there, so nothing is sent (and, with a
    delay set, no time is slept) for targets that need no change. A step with
    nothing left to change is dropped. Plain ``toggle`` (or no behavior), non-toggle
    steps and steps without entity targets pass through untouched.
    """
    if behavior not in (BEHAVIOR_FOLLOW_FIRST, BEHAVIOR_GROUP):
        return sequence
    if not isinstance(sequence, list):
        return sequence
    resolved: list = []
    for step in sequence:
        target = step.get("target") if isinstance(step, dict) else None
        service = (
            step.get("service") or step.get("action") if isinstance(step, dict) else None
        )
        if service not in _TOGGLE_SERVICES or not isinstance(target, dict):
            resolved.append(step)
            continue
        entities = target.get("entity_id")
        if isinstance(entities, str):
            entities = [entities]
        if not entities:
            resolved.append(step)
            continue
        states = {entity_id: is_on(entity_id) for entity_id in entities}
        known = [state for state in states.values() if state is not None]
        if behavior == BEHAVIOR_FOLLOW_FIRST:
            turn_on = not (known[0] if known else False)
        else:
            turn_on = not any(known)
        # Skip whatever is already in the wanted state. Entities with no known
        # state are still commanded, so they follow along once they can.
        pending = [e for e in entities if states[e] is not turn_on]
        if not pending:
            continue
        new_step = {
            key: value for key, value in step.items() if key not in ("service", "action")
        }
        new_step["service"] = _TURN_ON if turn_on else _TURN_OFF
        new_step["target"] = {"entity_id": pending}
        resolved.append(new_step)
    return resolved


_SPLIT_SERVICES = (*_TOGGLE_SERVICES, "automation.trigger", _TURN_ON, _TURN_OFF)


def _split_targets(step: object) -> list:
    """Split a toggle/trigger step into one step per target, in order."""
    if not isinstance(step, dict):
        return [step]
    service = step.get("service") or step.get("action")
    target = step.get("target")
    if service not in _SPLIT_SERVICES or not isinstance(target, dict):
        return [step]
    parts: list = []
    for key in ("entity_id", "device_id", "area_id"):
        values = target.get(key)
        if isinstance(values, str):
            values = [values]
        parts.extend({**step, "target": {key: [v]}} for v in values or ())
    return parts or [step]


def apply_delays(sequence: object, spec: "int | list[int] | None") -> object:
    """Run a gesture's actions one by one with a sleep between them.

    Each toggled/triggered target becomes its own action (other steps count as
    one action each), and a ``delay`` step is inserted before every action
    whose :func:`delay_for` is positive. With no (or an all-zero) spec the
    sequence is returned untouched, so everything still runs instantly.
    """
    if not isinstance(sequence, list) or not spec:
        return sequence
    if isinstance(spec, list) and not any(spec):
        return sequence
    actions = [part for step in sequence for part in _split_targets(step)]
    delayed: list = []
    for index, action in enumerate(actions):
        ms = delay_for(spec, index)
        if ms > 0:
            delayed.append({"delay": {"milliseconds": ms}})
        delayed.append(action)
    return delayed

# Title head format: ``{name} 🔘 [ {trigger} ]`` so the entry leads with the
# user's name (or ``🔘 {trigger}`` when no name is set). These markers are shared
# by ``mapping_title`` and its inverse, ``name_from_title``, so the round-trip
# stays consistent.
_BUTTON = "🔘"
_TITLE_PREFIX = f"{_BUTTON} "  # no-name head: ``🔘 {trigger}``
_TRIGGER_OPEN = " [ "
_TRIGGER_CLOSE = " ]"
_TRIGGER_SEP = " ⇒ "  # trigger ⇒ its gesture actions
_ACTION_SEP = " · "  # between individual gesture actions


def _entity_name(hass: "HomeAssistant | None", entity_id: str) -> str:
    """Friendly name for an entity, falling back to its id."""
    if hass is not None:
        state = hass.states.get(entity_id)
        if state:
            name = state.attributes.get("friendly_name")
            if name:
                return name
    return entity_id


def _summarize_action(action: object, hass: "HomeAssistant | None" = None) -> str:
    """Short, human description of a gesture's action sequence."""
    if not (isinstance(action, list) and action and isinstance(action[0], dict)):
        return "action"
    step = action[0]
    service = step.get("service") or step.get("action") or "action"
    target = step.get("target") if isinstance(step.get("target"), dict) else {}
    entities = target.get("entity_id")
    if entities:
        if isinstance(entities, str):
            entities = [entities]
        names = [_entity_name(hass, entity_id) for entity_id in entities[:2]]
        summary = ", ".join(names)
        if len(entities) > 2:
            summary += f" +{len(entities) - 2}"
        return summary if service in _TOGGLE_SERVICES else f"{service} → {summary}"
    suffix = "" if len(action) == 1 else f" +{len(action) - 1}"
    return f"{service}{suffix}"


def mapping_title(mapping: dict, hass: "HomeAssistant | None" = None) -> str:
    """Build a one-line, emoji-decorated summary used as the config entry title.

    Entity ids are shown as their friendly names when ``hass`` is provided and
    the entity is loaded, falling back to the raw id otherwise.

    Example:
    ``Laurentiu 🔘 [ Shelly Switch ] ⇒ 👆 Light A, Light B · ✌️ scene.x``
    """
    trigger = _entity_name(hass, mapping[CONF_TRIGGER_ENTITY])
    name = mapping.get(CONF_NAME)
    if name:
        head = f"{name} {_BUTTON}{_TRIGGER_OPEN}{trigger}{_TRIGGER_CLOSE}"
    else:
        head = f"{_TITLE_PREFIX}{trigger}"
    segments = [
        f"{emoji} {_summarize_action(mapping[key], hass)}"
        for emoji, key in (
            ("👆", CONF_SINGLE_CLICK_ACTION),
            ("✌️", CONF_DOUBLE_CLICK_ACTION),
            ("⏱️", CONF_LONG_PRESS_ACTION),
        )
        if mapping.get(key)
    ]
    return f"{head}{_TRIGGER_SEP}{_ACTION_SEP.join(segments)}" if segments else head


def name_from_title(
    title: str, mapping: dict, hass: "HomeAssistant | None" = None
) -> str | None:
    """Recover the user-facing name from a (possibly hand-edited) entry title.

    Inverse of :func:`mapping_title`'s head. HA's "edit name" dialog edits the
    whole title, so when a user renames an entry we reinterpret what they typed
    as the configured ``name``. Returns ``None`` when the title carries no
    custom name (i.e. it's just the trigger), so the caller can clear it.
    """
    # Keep only the head; drop any gesture summary.
    head = title.split(_TRIGGER_SEP, 1)[0]
    if _BUTTON in head:
        # ``{name} 🔘 [ {trigger} ]`` → the name is everything before the 🔘.
        # ``🔘 {trigger}`` (no name) yields an empty leading part → None.
        return head.split(_BUTTON, 1)[0].strip() or None
    # No 🔘 marker → the user cleared the decoration and typed a plain name.
    # Treat it as the new name unless it still equals the trigger's display.
    name = head.strip()
    trigger = _entity_name(hass, mapping[CONF_TRIGGER_ENTITY])
    if not name or name == trigger:
        return None
    return name
