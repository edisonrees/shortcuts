"""The smallest useful shortcut: ask for a name, then greet it.

    python examples/hello_world.py
    # or
    python -m shortcuts build examples/hello_world.py -o Hello.shortcut
"""

from pathlib import Path

from shortcuts import Color, Icon, Shortcut, Text, WorkflowType, glyph

shortcut = Shortcut(
    icon=Icon(color=Color.BLUE, glyph=glyph("hand")),
    types=[WorkflowType.SHOW_IN_SEARCH],
)

name = shortcut.ask("What is your name?")
shortcut.show_result(Text("Hello, ", name.output("Provided Input"), "!"))


if __name__ == "__main__":
    path = shortcut.save(Path(__file__).with_name("Hello.shortcut"))
    print(f"wrote {path}")
