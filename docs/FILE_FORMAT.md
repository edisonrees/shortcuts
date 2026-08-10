# The `.shortcut` file format

Everything here was recovered by taking apart a real, Apple-signed shortcut
(`tests/fixtures/Siri.shortcut`, 108,203 bytes, signed 2026-08-09) and is
reproduced by the code in `shortcuts/`. Where a value could not be confirmed
from that one file, it is marked as such.

## The layers

A signed shortcut is four formats nested inside each other:

```
Siri.shortcut
└── AEA1 ......... Apple Encrypted Archive, profile 0 (signed, not encrypted)
    ├── auth data ....... binary plist: {"SigningCertificateChain": [3 DER certs]}
    └── payload ......... LZFSE-compressed, SHA-256 checksummed
        └── AA01 ........ Apple Archive
            ├── entry: directory ""
            └── entry: file "Shortcut.wflow"
                └── binary plist ... the shortcut itself
```

An *unsigned* shortcut skips the outer three layers: the file is just the
property list. Both are accepted on import — unsigned ones only when "Allow
Untrusted Shortcuts" is enabled.

---

## Layer 1 — the AEA container

AEA is Apple's signed/encrypted archive format (`man aea` on macOS). Shortcuts
uses **profile 0**, `hkdf_sha256_hmac__none__ecdsa_p256`: nothing is encrypted,
but everything is authenticated with HMAC-SHA256, and the prologue carries an
ECDSA-P256 signature.

### Prologue layout

| Offset | Size | Contents |
| --- | --- | --- |
| `0x00` | 4 | magic `AEA1` |
| `0x04` | 3 | profile id (little-endian u24) — `0` for shortcuts |
| `0x07` | 1 | scrypt strength — `0` |
| `0x08` | 4 | auth data size |
| `0x0C` | *n* | auth data |
| | 128 | ECDSA signature, DER, zero-padded |
| | 32 | random key, the input to the main-key derivation |
| | 32 | main salt |
| | 32 | root header MAC |
| | 48 | root header |
| | 32 | MAC of the first cluster's segment headers |

In the sample: auth data is 2,204 bytes, and the root header reports an
original size of 129,196 bytes, 1 MB segments, 256 segments per cluster,
compression `e` (LZFSE), checksum `2` (SHA-256).

### Auth data

A binary plist with one key:

```python
{"SigningCertificateChain": [<leaf DER>, <intermediate DER>, <root DER>]}
```

The sample's chain is:

```
CN=6c67c2150ec84c46ad107e949b9d5904, O=Apple Inc.
  ← CN=Apple System Integration CA 4
    ← CN=Apple Root CA - G3
```

The leaf is issued per-shortcut by Apple's signing service and was valid from
the day the file was created. This is why you cannot mint a shortcut that iOS
treats as signed: the chain has to root in Apple's CA.

### Key derivation

Profile 0 has no secret, but it still derives keys — every HMAC in the file is
keyed. All derivations are HKDF-SHA256.

```
main_key = HKDF(ikm  = <the 32 random bytes from the prologue>,
                salt = <main salt>,
                info = b"AEA_AMK" + u24(profile) + u8(scrypt) + <signing pubkey>,
                len  = 32)
```

**The signer's public key is part of the derivation.** That is the one thing
that catches people out: you need the leaf certificate's public key (65 bytes,
uncompressed X9.62) just to *read* the archive, not only to check its
signature. `shortcuts.aea.decode` pulls it out of the auth data automatically,
and takes a `signature_pub_raw=` argument for containers that carry no chain.

From the main key:

| Key | Derivation |
| --- | --- |
| root header key | `HKDF(main_key, info=b"AEA_RHEK", len=32)` |
| cluster key *i* | `HKDF(main_key, info=b"AEA_CK" + u32(i), len=32)` |
| cluster header key | `HKDF(cluster_key, info=b"AEA_CHEK", len=32)` |
| segment key *i* | `HKDF(cluster_key, info=b"AEA_SK" + u32(i), len=32)` |

For encrypted profiles these keys are 80 bytes — 32 for the MAC, then an AES key
and nonce. At 32 bytes there is nothing to encrypt with, which is exactly why
profile 0 is cleartext.

### MACs

```
MAC(key, data, salt) = HMAC-SHA256(key[:32], salt || data || u64_le(len(salt)))
```

with these salts:

- **root header** — `first_cluster_mac || auth_data`
- **cluster header** — `next_cluster_mac || all_segment_macs`
- **segment** — empty

Clusters chain *backwards*: each cluster header holds the MAC of the next one,
so an encoder has to build them last-to-first. The last cluster's "next" MAC is
random filler.

### Signature

ECDSA-P256 over SHA-256 of the whole prologue with the 128-byte signature field
zeroed. `aea` also writes archives with an all-zero signature, to be signed
later.

### Root header (48 bytes)

| Offset | Size | Field |
| --- | --- | --- |
| `0x00` | 8 | original payload size |
| `0x08` | 8 | total archive size |
| `0x10` | 4 | segment size (≥ `0x4000`, default `0x100000`) |
| `0x14` | 4 | segments per cluster (≥ 32, default 256) |
| `0x18` | 1 | compression: `-` none, `4` LZ4, `b` LZBITMAP, `e` LZFSE, `f` LZVN, `x` LZMA, `z` zlib |
| `0x19` | 1 | checksum: 0 none, 1 MurmurHash64A (seed `0xE2236FDC26A5F6D2`), 2 SHA-256 |
| `0x1A` | 22 | zero |

Each segment header is `u32 original_size`, `u32 compressed_size`, then the
checksum. A segment that did not shrink is stored raw — you can tell because
the two sizes are equal.

---

## Layer 2 — the Apple Archive

A flat sequence of entries:

```
"AA01"  u16 header_size  <fields…>  <blob payloads…>
```

Each field is a 3-character key plus a 1-character subtype:

| Subtype | Value |
| --- | --- |
| `1` `2` `4` `8` | unsigned integer of that width |
| `P` | u16 length, then UTF-8 |
| `A` `B` `C` | blob: u16/u32/u64 length; bytes stored after the header |
| `T` | timespec: i64 seconds, u32 nanoseconds |

The sample's two entries, exactly as written:

```
TYP=1 'D'  PAT=P ""              MOD=2 0o755  MTM=T (1786241165, 951753706)
TYP=1 'F'  PAT=P "Shortcut.wflow" MOD=2 0o644  MTM=T (1786241165, 951753706)  DAT=B <129,608 bytes>
```

`shortcuts.applearchive` rebuilds this byte for byte — there is a test for it.

---

## Layer 3 — `Shortcut.wflow`

A binary property list. Top-level keys from the sample:

| Key | Type | Sample value |
| --- | --- | --- |
| `WFWorkflowActions` | array | the 46 actions |
| `WFWorkflowClientVersion` | string | `"5025.0.25.103"` |
| `WFWorkflowMinimumClientVersion` | int | `900` (iOS 16) |
| `WFWorkflowMinimumClientVersionString` | string | `"900"` |
| `WFWorkflowIcon` | dict | see below |
| `WFWorkflowTypes` | array | `["Watch", "WFWorkflowTypeShowInSearch"]` |
| `WFWorkflowInputContentItemClasses` | array | 19 `WF*ContentItem` names |
| `WFWorkflowOutputContentItemClasses` | array | `[]` |
| `WFWorkflowImportQuestions` | array | 3 questions |
| `WFWorkflowHasOutputFallback` | bool | `false` |
| `WFWorkflowHasShortcutInputVariables` | bool | `false` |
| `WFQuickActionSurfaces` | array | `[]` |

Note there is no name field — a shortcut's name is its filename.

### Icon

```python
{"WFWorkflowIconStartColor": -1263359489, "WFWorkflowIconGlyphNumber": 61440}
```

The colour is RGBA-8 stored as a **signed** 32-bit integer:
`-1263359489 & 0xFFFFFFFF == 0xB4B2A9FF`, the default grey. Glyph `61440` is the
Shortcuts logo; `shortcuts/glyphs.py` has 508 named glyphs.

### Actions

```python
{
  "WFWorkflowActionIdentifier": "is.workflow.actions.setvariable",
  "WFWorkflowActionParameters": {"WFInput": …, "WFVariableName": "A", "UUID": …},
}
```

The `UUID` lives *inside* the parameters, and only appears on actions whose
output something else refers to.

### How values are serialized

Four shapes, discriminated by `WFSerializationType`:

**1. Bare plist values.** Strings, numbers, booleans, data, dicts — written as
themselves. `"WFTextActionText": "vvags"`.

**2. `WFTextTokenAttachment`** — a reference to a single value:

```python
{"Value": {"Type": "ActionOutput",
           "OutputUUID": "755F6B27-…",
           "OutputName": "Dictated Text"},
 "WFSerializationType": "WFTextTokenAttachment"}
```

`Type` is one of `ActionOutput`, `Variable` (with `VariableName`),
`ExtensionInput` (the shortcut's input), `Ask`, `Clipboard`, `CurrentDate`,
`DeviceDetails`. `OutputName` is only the label shown in the editor; the
`OutputUUID` is what binds the reference.

**3. `WFTextTokenString`** — text with tokens interpolated:

```python
{"Value": {"string": "…?key=￼",
           "attachmentsByRange": {"{98, 1}": {"Type": "Variable",
                                              "VariableName": "key"}}},
 "WFSerializationType": "WFTextTokenString"}
```

Each token becomes one `U+FFFC OBJECT REPLACEMENT CHARACTER` in the string, and
the range key is `{location, length}` — an `NSRange`, so **the offset counts
UTF-16 code units, not Python characters**. That difference shows up the moment
an emoji appears before a token. Verified against the sample: the URL's
placeholder sits at index 98 of a 99-unit string, and a 1,406-character prompt
has its attachment at 1,318.

**4. `WFDictionaryFieldValue`** — an ordered key/value table:

```python
{"Value": {"WFDictionaryFieldValueItems": [
    {"WFKey":   {"Value": {"string": "Content-Type"},
                 "WFSerializationType": "WFTextTokenString"},
     "WFItemType": 0,
     "WFValue": {"Value": {"string": "application/json"},
                 "WFSerializationType": "WFTextTokenString"}}]},
 "WFSerializationType": "WFDictionaryFieldValue"}
```

`WFItemType`: 0 text, 1 dictionary, 2 array, 3 number, 4 boolean. Note that keys
and values here always use the wrapped form, even with no tokens in them.

### Aggrandizements

"Get a property of" / "coerce" modifiers, attached to a token:

```python
{"Type": "ActionOutput", "OutputUUID": "531F4C13-…",
 "OutputName": "Dictionary Value",
 "Aggrandizements": [{"Type": "WFPropertyVariableAggrandizement",
                      "PropertyName": "File Size"}]}
```

Types: `WFPropertyVariableAggrandizement` (`PropertyName`),
`WFCoercionVariableAggrandizement` (`CoercionItemClass`),
`WFDictionaryValueVariableAggrandizement` (`DictionaryKey`),
`WFDateFormatVariableAggrandizement`.

The sample uses the File Size trick to test whether the model's reply was empty.

### Control flow

Control-flow statements are a *run of sibling actions* sharing a
`GroupingIdentifier`, not a nested structure. `WFControlFlowMode` says which
marker each one is: **0** start, **1** middle, **2** end.

```
12  conditional  mode=0  WFCondition=101  WFInput=…   ← if
13    speaktext                                        ← then branch
…
21  conditional  mode=1                                ← else
22  conditional  mode=2                                ← end if
```

Shortcuts writes the `mode=1` marker for a conditional **even when the else
branch is empty** — group `FDAC9C09` in the sample does exactly that. Repeat
loops have no middle marker at all, only 0 and 2. Menus
(`is.workflow.actions.choosefrommenu`) use one `mode=1` marker per item,
carrying `WFMenuItemTitle`.

A conditional's input has one extra layer of wrapping that no other action uses:

```python
"WFInput": {"Type": "Variable", "Variable": <WFTextTokenAttachment>}
```

The value compared against goes in `WFConditionalActionString` (text) or
`WFNumberValue` (numbers).

`WFCondition` values:

| Value | Meaning | | Value | Meaning |
| --- | --- | --- | --- | --- |
| 0 | is less than | | 9 | ends with |
| 1 | is less than or equal to | | 99 | contains |
| 2 | is greater than | | 100 | has any value |
| 3 | is greater than or equal to | | 101 | does not have any value |
| 4 | is | | 999 | does not contain |
| 5 | is not | | 1002 | is today |
| 8 | begins with | | 1003 | is between |

101 is confirmed by the sample — it retries dictation when the transcript has no
value. The rest come from [Cherri](https://github.com/electrikmilk/cherri)'s
compiler tables.

### Import questions

Asked once, when the shortcut is installed; the answer is written into a
parameter of an existing action:

```python
{"ParameterKey": "WFTextActionText",
 "Category": "Parameter",
 "ActionIndex": 26,
 "Text": "Create your Google Gemini API key…",
 "DefaultValue": ""}
```

`ActionIndex` is a plain index into `WFWorkflowActions`, so inserting an action
invalidates every question after it. This is how the sample ships without
embedding an API key, and how it lets each installer pick their own Focus mode.

### Icon colours

| Name | Value | | Name | Value |
| --- | --- | --- | --- | --- |
| Red | 4282601983 | | Dark Blue | 946986751 |
| Dark Orange | 4251333119 | | Violet | 2071128575 |
| Orange | 4271458815 | | Purple | 3679049983 |
| Yellow | 4274264319 | | Pink | 3980825855 |
| Green | 4292093695 | | Dark Gray | 255 |
| Teal | 431817727 | | Gray | 3031607807 |
| Light Blue | 1440408063 | | Taupe | 2846468607 |
| Blue | 463140863 | | | |

Published references disagree about which of the last two is "gray" and which is
"taupe"; 3031607807 is the one Shortcuts uses by default.

---

## What the sample shortcut does

46 actions, a Siri replacement backed by Gemini:

1. Three base64 blobs decoded into MP3 chime sounds, stashed in variables.
2. Dictate; if nothing was heard, apologise and retry once, then give up.
3. Build a JSON request body as text, with the transcript interpolated.
4. Turn on a "Generating…" Focus, POST to
   `generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent`,
   turn the Focus back off.
5. Walk `candidates[0].content.parts[0].text`.
6. If that came out empty, apologise and dump the raw response; otherwise speak
   the answer.

`examples/voice_assistant.py` rebuilds this with the library, minus the sounds.

---

## Signing

`shortcuts.aea.encode` writes structurally valid containers, and
`Shortcut.save(sign_with=key)` will wrap a shortcut in one. **Apple's platforms
will still reject it**, because the leaf certificate has to chain to Apple's
root. There are only two ways to get a genuinely signed shortcut:

```sh
shortcuts sign --mode anyone           -i In.shortcut -o Out.shortcut  # macOS
shortcuts sign --mode people-who-know-me -i In.shortcut -o Out.shortcut
```

`anyone` round-trips through Apple's signing service; `people-who-know-me` signs
with your iCloud identity. For personal use, an unsigned shortcut imported with
"Allow Untrusted Shortcuts" turned on works fine, and is what this library
writes by default.

## References

- [The Apple Wiki: Apple Encrypted Archive](https://theapplewiki.com/wiki/Apple_Encrypted_Archive)
- [kinnay/AEA](https://github.com/kinnay/AEA) — the AEA format writeup this
  implementation was checked against
- [electrikmilk/cherri](https://github.com/electrikmilk/cherri) — condition
  codes, colour values, and the glyph table
- [sebj/iOS-Shortcuts-Reference](https://github.com/sebj/iOS-Shortcuts-Reference)
- `man aea`, `man shortcuts` on macOS
