# Dorico's Remote Control API, as Dorico answers it

What a client has to know to talk to a running Dorico over its Remote Control API: how to connect, what to
send, what comes back, and where Dorico accepts something wrong without saying so.

Everything here was asked of Dorico itself: **Dorico Pro 6.2.51 on macOS, 31 December 2026**, on copies of
two small test projects (KNOWLEDGE.md, LIVE-85 to LIVE-93; a few older findings carry their own id). It is
not a copy of Steinberg's documentation, which developers get from Steinberg on request, and it differs
from it in places. It is not a promise about other versions either: name the Dorico version when you rely
on a line, and test again after an update.

The bridge's own client is `dorico_bridge/live.py` (`RemoteControl`); from the command line,
`dorico-bridge live remote getstatus`.

## Connecting

Turn Remote Control on in Dorico's Preferences. Dorico then listens for WebSocket connections on
`127.0.0.1`, port `4560`, and nowhere else: `::1` and the computer's network address refuse the connection
(LIVE-17, LIVE-91). The client has to run on the same computer.

Two headers of the WebSocket upgrade decide whether Dorico lets a client in (LIVE-91):

| Header | Accepted | Refused |
|---|---|---|
| `Origin` | no header, an empty one, `null`, `file://` (also with a path), the bare `127.0.0.1` | `403 Access Forbidden` for `http://127.0.0.1` (with or without the port), `https://127.0.0.1`, `ws://127.0.0.1`, `127.0.0.1:4560`, `localhost`, `http://localhost` and every other origin tried |
| `Host` | `127.0.0.1` or `127.0.0.1:4560` | with `localhost:4560` the upgrade is accepted, and `connect` is then never answered |

In practice:

- A program (Python, Node, a Stream Deck plugin) connects to `ws://127.0.0.1:4560` and sends no `Origin`.
  Do not write `localhost`.
- A web page opened from a file can connect. A page served by a web server cannot, not even by a server on
  the same computer: the browser sends the page's address as `Origin`, and Dorico refuses it. Such a page
  needs a small local program between itself and Dorico.

### Handshake

The first message must be `connect`; anything else and Dorico closes the connection.

```json
{"message": "connect", "clientName": "my-tool", "handshakeVersion": "1.0"}
```

The first time, Dorico asks the user whether "my-tool" may connect. After *Allow* it sends a token, the
client sends it back, and Dorico confirms:

```json
{"message": "sessiontoken", "sessionToken": "…"}
{"message": "acceptsessiontoken", "sessionToken": "…"}
{"message": "response", "code": "kConnected"}
```

Keep the token. Sent with the next `connect` (same `clientName`, same `handshakeVersion`, plus
`"sessionToken": "…"`), it brings `kConnected` at once, with no question to the user. The bridge keeps its
token in `~/.dorico-bridge/session.json`. After a Dorico update the question can come again.

`{"message": "disconnect"}` makes Dorico close the connection.

## Requests

Every message is one JSON object with a `message` name. A request that reads something is answered by a
message of its own; everything else, and every error, by `response`.

| Send | Fields | Dorico answers |
|---|---|---|
| `getappinfo` | `info`: `"version"` (required) | `version`: `variant` (`Pro`), `number` (`6.2.51`) |
| `getstatus` | | `status`: 79 keys in 6.2.51 (below) |
| `getcommands` | | `commandlist`: `commands`, each with `name` and, where it has them, `displayName`, `requiredParameters`, `optionalParameters` (1089 commands in 6.2.51) |
| `command` | `command`: `Name?Param=value&Param=value` | `response` `kOK`: accepted, not done (below) |
| `getflows` | | `flowslist`: `openScoreID`, `flows` (`flowID`, `flowName`) |
| `getlayouts` | | `layoutslist`: `openScoreID`, `layouts` (`layoutID`, `layoutName`, `layoutNumber`, `layoutType`: `kFullScoreLayout`, `kPartLayout`, `kCustomScoreLayout`) |
| `getoptions` | `optionsType`: `kEngraving`, `kLayout` or `kNotation`; `layoutID` (required for `kLayout`); `flowID` (required for `kNotation`) | `optionslist`: `options`, each with `path`, `valueType`, `currentValue` and, for enums, `enumValues` |
| `setoptions` | `optionsType`; `optionvalues`: `[{"path": …, "value": …}, …]`; `layoutIDs` or `flowIDs` (below) | `response` `kOK`, then notifications |
| `getproperties` | | `propertieslist` for the selection: `currentScope` (`kLocal`, `kGlobal`), `eventTypes`, `properties` (`name`, `valueType`, and where they apply `currentValue`, `enumValues`, `setGlobally`) |
| `getlibrarycollections` | | `librarycollectionslist`: `collections` (50 names in 6.2.51) |
| `getlibraryentities` | `collection`: a name from that list | `libraryentitieslist`: `libraryentities`, each with `entityID` and `name` (playing technique appearances also `playbackTechniqueID`) |
| `getplaybacktechniques` | | `playbacktechniqueslist` for the top instrument of the selection: `expressionmaps`, `drumkitnotemaps` (below) |

There is no message that sets a property; properties are set with commands.

### What Dorico sends without being asked

`status` (often only the keys that changed, so a short `status` is not the answer to `getstatus`: the full
one has `hasScore`), `selectionchanged`, `optionschanged`, `librarychanged` and
`playbackconfigurationchanged`. They arrive between a request and its reply, and before the reply to the
next request. A client has to put them aside by name instead of taking the next message for its answer.

### Errors

`{"message": "response", "code": "kError", "detail": …}`. Details seen:

| `detail` | When |
|---|---|
| `kUnhandledMessage` | a message name Dorico does not know; `command` without `command`; `getappinfo` without `info`; `setoptions` with a value that is not a JSON string |
| `kInvalidIDSpecified` | `getoptions` without the id it needs or with one that does not exist; `layoutIDs` Dorico cannot read |
| `kNoScore` | `getoptions` without `optionsType` or with one that does not exist (also with a score open) |
| `kCommandNotAllowed` | a command Dorico will not run now, for example a Play command in the seconds after a project opens |

Some wrong requests get no error at all: `getlibraryentities` without `collection`, or with a collection
that does not exist, is answered with an empty list; `setoptions` without `optionvalues` with an empty
message.

## Commands: `kOK` means accepted

`kOK` says Dorico took the command into its queue. It does not say the command ran, and not that it did
what you wanted. There is no message that reports the end of a command. What the bridge does instead:
read the result back (`getoptions`, `getstatus`, `getproperties`), and treat an action as done when
Dorico's log shows it and a result as real when the saved file shows it (LIVE-1, LIVE-15). Neither the log
nor the file is a stable interface.

Parameter values are written as typed, not URL-encoded (LIVE-41). `getcommands` gives the parameter names;
their values are learned from Dorico's log while doing the same thing by hand, and from experiments
([commands-6.2.md](commands-6.2.md), [command-modes-6.2.md](command-modes-6.2.md)).

While a modal dialog is open in Dorico, commands wait in its queue and are still answered `kOK`.

## Options

`getoptions` lists every option with its path, type and value: 1569 engraving, 242 layout and 132 notation
options (LIVE-37, counted on 6.2.40). Values are strings: `true`, `kMatchingNoteDuration`, `7/10`, `150`, `0.500000`.

`setoptions` sets them (LIVE-86):

```json
{"message": "setoptions", "optionsType": "kLayout", "layoutIDs": "kAllPartLayouts",
 "optionvalues": [{"path": "verticalStaveGapOptions.staveScaleForGalleyView", "value": "130"}]}
```

Dorico answers `kOK` at once and then pushes `optionschanged` and `status`. Several options go in one
message. The change can be undone (`Edit.Undo` brings the old value back). Dorico turns the message into
the commands `Engrave.SetEngravingOptions`, `Project.Layout.SetOptions` and
`Project.Flow.SetNotationOptions` (LIVE-38), which can be sent directly as well.

Which layouts or flows (LIVE-87):

| `layoutIDs` | Changes |
|---|---|
| left out | the layout in front |
| `"kAll"`, `"kAllPartLayouts"`, `"kAllFullScoreLayouts"` | those layouts |
| `"kAllCustomScoreLayouts"` | `kInvalidIDSpecified` in a project without custom score layouts (not tried in one that has them) |
| `"1,2"` | layouts 1 and 2 (ids from `getlayouts`; no space after the comma) |

`flowIDs` works the same way: left out (the flow in front), `"kAll"`, or ids.

### Dorico checks almost nothing

This is the part to read twice. Each line below was answered `kOK`.

| Sent | What happened |
|---|---|
| a flow id that does not exist (`"flowIDs": "9999"`) | **Dorico shows the modal dialog "An error occurred" and stops running commands until someone closes it.** Every later command waits behind the dialog and is still answered `kOK`. |
| `layoutIDs` as a JSON number or list, or the singular `layoutID` | ignored: the layout in front changes instead |
| a path that does not exist | nothing (a good option in the same message is set) |
| a bool written `True`, `TRUE`, `yes`, `on`, `true` with a space, or anything else | false. Only `true` and `1` are true. |
| a stave unit written as a decimal (`0.9`, `0,9`) | cut at the point or comma: `0`. Write a fraction: `9/10`. (`1 1/2` sets `1/2`.) |
| an integer written `140.7` or `1e2` | the digits at the start: `140`, `1` |
| a double with a comma (`0,6`) or as a fraction (`3/5`) | cut there: `0`, `3`. Write `0.6`. |
| a word, or the empty string, for a number | `0` |
| an enum name that does not exist, a number, the empty string | the FIRST value of that enum |

Refused, with `kInvalidIDSpecified` and no change: ids with a space (`"1, 2"`), a selector that does not
exist. Refused with `kUnhandledMessage`: a `value` that is not a JSON string.

So the client is the one that checks (LIVE-93):

1. Take ids only from `getflows` and `getlayouts` of the project that is open now.
2. Take the path, the type and, for an enum, the allowed names from `getoptions`, and write the value the
   way `currentValue` is written.
3. Read the option back afterwards.

The bridge does this in `live_set_option` (`dorico_bridge/options_api.py`, `check_value`).

One option is known to crash Dorico when set: `customPlayerOrder` (LIVE-38, 6.2.40).

## Library and playback techniques

`getlibrarycollections` names the collections of the open project, among them
`kInstrumentCollection`, `kPlayingTechniqueCollection`, `kExpressionMapCollection`,
`kDrumKitNoteMapCollection`, `kParagraphStyleCollection`, `kFontStyleCollection`, `kLineStyleCollection`,
`kNoteheadSetCollection`, `kTempoPresetCollection` (LIVE-89). `getlibraryentities` gives the ids and names
in one of them; options of an entity type hold ids of this kind (`noteheadset.large`). No collection lists
playback templates.

`getplaybacktechniques` (LIVE-90) describes how the top instrument of the selection is played back:

- `expressionmaps`: `expressionMapID` and its entries, each with `type` (`kBase` or `kAddOn`) and
  `playbackTechniqueIDs`;
- `drumkitnotemaps`: `drumKitNoteMapID` and its entries, each with `instrumentID`, `name`, `pitch` and
  `playbackTechniqueIDs`.

With nothing selected both lists are empty. They can be empty with a selection too (one of the two test
projects gave nothing after Select All; why is not known yet).

## Status

A full `status` has 79 keys in 6.2.51. The ones the bridge uses most:

| Key | Says |
|---|---|
| `hasScore`, `activeOpenScoreID`, `activeViewContainerID` | is a project open, and the ids commands ask for |
| `windowMode` | `kSetupMode`, `kWriteMode`, `kEngraveMode`, `kPlayMode`, `kPrintMode` |
| `hasSelection`, `selectedEventType` | is anything selected, and what kind |
| `canUndo`, `notReadOnly` | can the last change be undone; can the project be changed |
| `noteInputActive`, `inStepTimeInput`, `noteInputMode`, `duration`, `rhythmDots`, `accidental`, `restMode` | note input and what the caret would enter |
| `inPlayback`, `isRecording`, `clickEnabled`, `cycleEnabled`, `activatedForPlayback` | playback |
| `pagePositionPolicy`, `zoomPercent` | the view (`kGalleyView`, page views) |
| `…Shown`, `show…`, `highlight…` | panels, signposts and colours of the view |

Between the five modes only `windowMode`, `bottomPanelShown` and `rightPanelShown` differed in our project.

## Not tried

- A token sent with another client name or another handshake version.
- An id that does not exist in `layoutIDs` (after what `flowIDs` did).
- Windows. Everything above is macOS.
