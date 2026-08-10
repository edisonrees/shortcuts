"""Every control-flow shape the library can build: if/else, repeat, and menus.

    python examples/control_flow.py

Control-flow actions come in threes — a start marker, an else marker, and an end
marker, all sharing one ``GroupingIdentifier``. The context managers here write
the closing markers for you.
"""

from pathlib import Path

from shortcuts import Color, Condition, Icon, Shortcut, Text, Variable, glyph

shortcut = Shortcut(icon=Icon(color=Color.PURPLE, glyph=glyph("gear")))

answer = shortcut.ask("How many times?")
shortcut.set_variable("count", answer.output("Provided Input"))

# --- if / else -------------------------------------------------------------
with shortcut.if_(Variable("count"), Condition.GREATER_THAN, 0) as branch:
    shortcut.speak(Text("Counting to ", Variable("count")))

    # --- repeat ------------------------------------------------------------
    with shortcut.repeat(3):
        # "Repeat Index" is a variable Shortcuts provides inside the loop.
        shortcut.speak(Text("Iteration ", Variable("Repeat Index")))

    with branch.otherwise():
        shortcut.speak("Nothing to count.")

# --- repeat with each ------------------------------------------------------
items = shortcut.list("apples", "pears", "plums")
with shortcut.repeat_each(items.output("List")):
    shortcut.speak(Variable("Repeat Item"))

# --- menu ------------------------------------------------------------------
with shortcut.menu("What next?", ["Copy it", "Say it", "Stop"]) as menu:
    with menu.case("Copy it"):
        shortcut.set_clipboard(Variable("count"))
    with menu.case("Say it"):
        shortcut.speak(Variable("count"))
    with menu.case("Stop"):
        shortcut.exit()


if __name__ == "__main__":
    path = shortcut.save(Path(__file__).with_name("ControlFlow.shortcut"))
    print(f"wrote {path} ({len(shortcut)} actions)\n")
    print(shortcut.describe())
