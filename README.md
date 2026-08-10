# shortcuts

Read and write Apple Shortcuts (`.shortcut`) files from Python.

Built by taking a real, Apple-signed shortcut apart layer by layer — the
findings are written up in **[docs/FILE_FORMAT.md](docs/FILE_FORMAT.md)**, and
the library reproduces every layer:

```
.shortcut ─ AEA1 container ─ Apple Archive ─ Shortcut.wflow ─ binary plist
            signed, HMAC'd   AA01 entries    the shortcut     actions + metadata
```

No dependencies for building shortcuts. Reading Apple-signed ones needs
`cryptography` (signature check) and `pyliblzfse` (Apple compresses with LZFSE).

## Install

```sh
git clone https://github.com/edisonrees/shortcuts && cd shortcuts
pip install -e .                 # building only
pip install -e '.[signed]'       # + reading Apple-signed shortcuts
```

## Create a shortcut

```python
from shortcuts import Shortcut, Text, Color, Icon, Condition, Variable, glyph

sc = Shortcut(icon=Icon(color=Color.BLUE, glyph=glyph("robot")))

answer = sc.ask("What's your name?")
sc.set_variable("name", answer.output("Provided Input"))

with sc.if_(Variable("name"), Condition.HAS_ANY_VALUE) as branch:
    sc.speak(Text("Hello, ", Variable("name"), "!"))
    with branch.otherwise():
        sc.speak("Hello, stranger.")

sc.save("Greet.shortcut")
```

AirDrop or copy the file to a device and open it. Unsigned shortcuts import
once **Settings → Shortcuts → Allow Untrusted Shortcuts** is on. To share one
properly, sign it on a Mac:

```sh
shortcuts sign --mode anyone -i Greet.shortcut -o Greet-signed.shortcut
```

## Take one apart

```sh
python -m shortcuts info Siri.shortcut
```

```
container:  AEA1 (signed), 108,203 bytes
certificates: 3
  [0] C=US,O=Apple Inc.,CN=6c67c2150ec84c46ad107e949b9d5904  (issuer: …CA 4)
  …
46 actions | icon GRAY/glyph 61440 | client 5025.0.25.103 | types ['Watch', …]
 10 dictatetext
 11 setvariable  WFVariableName='A'
 12 conditional [start]
 13   speaktext  WFText="Sorry, I didn't quite get that. Could you try again?"
 …
 28 downloadurl  WFURL='https://generativelanguage.googleapis.com/v1beta/models/'…
 44 playsound  WFInput='$Conplete'
 45 speaktext  WFText='[Dictionary Value]'
```

Or from Python:

```python
sc = Shortcut.load("Siri.shortcut")     # verifies the ECDSA signature
print(sc.describe())
print(sc[28].parameters["WFHTTPMethod"])
```

## CLI

| Command | What it does |
| --- | --- |
| `info FILE` | certificate chain, metadata, and an indented action listing |
| `extract FILE [-f json\|xml\|binary]` | dump the underlying `Shortcut.wflow` |
| `build SCRIPT -o OUT` | run a builder script and save its `shortcut` variable |
| `repack FILE -o OUT [--self-sign]` | rewrite, optionally in an AEA container |

## The API

### Values

Anything you pass as a parameter is serialized for you.

| | |
| --- | --- |
| `Variable("name")` | a named variable |
| `action.output("Text")` | another action's output; binds by UUID |
| `ShortcutInput()`, `Clipboard()`, `CurrentDate()`, `AskEachTime()` | built-ins |
| `Text("Hi ", var, "!")` | text with tokens interpolated |
| `DictionaryValue({...})` | a key/value table (HTTP headers, JSON bodies) |

Tokens chain modifiers: `response.output("Dictionary Value").key("text").property("File Size")`.

`Text` positions its tokens by UTF-16 code unit, the way `NSRange` does, so
emoji before a token don't shift it out of place.

### Actions

Around forty helpers cover the common actions — `text`, `speak`, `dictate`,
`ask`, `get_contents_of_url`, `get_dictionary_value`, `set_variable`,
`set_clipboard`, `play_sound`, `set_focus`, `run_shortcut`, and so on. Each one
knows its identifier and its output label.

For anything else, name the action directly — nothing needs to be known in
advance:

```python
sc.action("is.workflow.actions.getbatterylevel")
sc.action("is.workflow.actions.gettext", WFTextActionText="hello")
```

### Control flow

Control-flow statements are flat runs of marker actions sharing a
`GroupingIdentifier`. The context managers write the closing markers, including
the empty-else marker Shortcuts expects on a conditional:

```python
with sc.if_(x, Condition.CONTAINS, "yes") as branch:
    ...
    with branch.otherwise():
        ...

with sc.repeat(3): ...
with sc.repeat_each(items.output("List")): ...

with sc.menu("Pick one", ["A", "B"]) as m:
    with m.case("A"): ...
    with m.case("B"): ...
```

### Import questions

Ask the installer for a value instead of baking it into the file — API keys,
Focus modes, and anything else that shouldn't be shared:

```python
key = sc.text("")
sc.set_variable("key", key.output("Text"))
sc.ask_on_import(key, "WFTextActionText", "Paste your API key")
```

## Examples

| File | |
| --- | --- |
| [`examples/hello_world.py`](examples/hello_world.py) | ask a question, show an answer |
| [`examples/control_flow.py`](examples/control_flow.py) | if/else, repeat, repeat-each, menus |
| [`examples/voice_assistant.py`](examples/voice_assistant.py) | the sample shortcut rebuilt: dictate → Gemini → speak |

```sh
python examples/voice_assistant.py
```

## Tests

```sh
pip install pytest && python -m pytest tests
```

44 tests. Beyond the unit tests, they check the things that are easy to get
subtly wrong:

- the Apple Archive rebuilds from the real sample **byte for byte**;
- the document model round-trips the real sample's plist with **no loss**;
- every `WFTextTokenString` in the sample re-serializes **identically**;
- AEA containers survive a round trip, across compression algorithms and
  multi-cluster payloads, and tampering is caught.

The sample-based tests skip themselves if `tests/fixtures/Siri.shortcut` or the
optional dependencies are missing.

## Limits

- **Signing.** The AEA writer produces valid containers, but Apple only trusts
  certificates chaining to its own root — use `shortcuts sign` on macOS for a
  shortcut anyone can import.
- **AEA profiles.** Only profile 0 (signed, unencrypted) is implemented, since
  that is what Shortcuts uses. The encrypted profiles raise a clear error;
  [python-aea](https://github.com/kinnay/AEA) handles those.
- **Action coverage.** Parameter names are per-action and there are hundreds of
  actions. The helpers cover the common ones; `sc.action(...)` covers the rest.
  The quickest way to learn an unfamiliar action is to build it in the
  Shortcuts editor and run `python -m shortcuts extract` on it.

## Credits

Format details cross-checked against [kinnay/AEA](https://github.com/kinnay/AEA),
[electrikmilk/cherri](https://github.com/electrikmilk/cherri), and
[sebj/iOS-Shortcuts-Reference](https://github.com/sebj/iOS-Shortcuts-Reference).
The glyph names come from `pfgithub/scpl` by way of Cherri.
