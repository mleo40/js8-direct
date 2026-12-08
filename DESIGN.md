# JS8 Direct: design

A simple chat app for JS8, for off-grid and EmComm Tools users who talk to
known stations. No random contacts.

## Rules

- Directed contacts only. You message contacts and groups you added. Strangers
  who call you show up as a request to add or ignore.
- Only saved contacts get automatic replies (SNR?, STATUS?, HEARING?, ...).
- Works fully offline. Nothing comes from the internet.
- Missing data is hidden, never shown as "unknown".
- Chats with contacts and groups are saved. Background traffic is kept only
  while the app runs.

## How it works

- JS8Call 3.0.3 does the radio work, started as its own instance
  (`-r Direct`, API port 2443). ETC's JS8Call 2.2.0 stays as is.
- JS8 Direct talks to it over the JSON TCP API.
- et-radio owns the radio. JS8 Direct only reads band and frequency.
- Messages to a contact are sent in one-hop relay form (`CALL>TEXT`). They are
  checksummed and the recipient's JS8Call answers with an automatic ACK, which
  shows as "Heard by". Plain directed text gets no ACK. Group messages get none.
- Our JS8Call build carries four patches (`patches/`):
  - its auto-reply confirmation popup appears only if no API client answers
    within 3 seconds
  - it starts minimized when `JS8_START_MINIMIZED` is set
  - `WINDOW.GET_DIALOGS` lists its open message boxes, and `WINDOW.RAISE`
    also un-minimizes
  - `WINDOW.CLOSE` closes it like its close button (settings saved, radio
    released). JS8 Direct sends it when it quits.
- JS8Call runs on X11 (XWayland) and opens before JS8 Direct, so it stays
  behind. When it has an error box open, JS8 Direct shows a banner with a
  "Show JS8Call" button (also in Settings). On Wayland, GNOME won't let it
  come forward.
- JS8Call 3.0.3 (Qt 6) lists sound cards by PipeWire node, not ALSA name. The
  launcher finds the nodes of the ET_AUDIO card (`pw-dump`) and saves them as
  JS8Call's input and output.

## Relays and mail

- Who hears whom is learned from overheard traffic, nothing is sent for it:
  stations I decode, and replies that prove a station heard another (ACK, SNR
  reports, HEARING lists, QUERY CALL answers, relays passing messages on).
  Latest report per pair and direction only. Pairs of contacts (or me) are
  saved; the rest are kept while the app runs. Reports older than 2 hours
  aren't used.
- When a contact hasn't been heard for 30 minutes, the chat suggests the
  contact who best links us (weaker of the two legs, fresher first, one-way
  reports count less). "Send via" sends `RELAY>CALL>TEXT`; the recipient's
  ACK comes back through the relay. "Ask first" sends `QUERY CALL`, which the
  relay answers with SNR and age. Only contacts are suggested as relays.
- Mail: a station holding mail for me says so in a heartbeat answer or to
  `QUERY MSGS` (MAIL? button). "Pick up" sends `QUERY MSG <id>` and keeps
  collecting while the mailbox says more is waiting. Mail from a contact goes
  to their chat; from anyone else, to "Calling you".
- Leaving mail: "Leave at" sends `MAILBOX MSG TO:CALL TEXT`. The mailbox
  stores it and ACKs ("Held"); when the recipient collects it we may overhear
  the hand-over ("Picked up"). Suggested mailboxes are contacts with any
  report linking them to the recipient (any age) that I can reach now.

## Screens

- Main: two columns (groups and contacts, thread). Contact details slide out.
  Quick buttons (SNR?, STATUS?, HEARING?, QSL?, 73) in contact and group
  chats. For 10 minutes after a group query, replies go to that group's
  thread, from members who aren't contacts too.
- Map: US map with your grid square and your contacts' squares, distance and
  bearing. Alaska and Hawaii insets. Non-US contacts not drawn.
- Settings: heartbeat interval, reply mode, groups, API port.

## API used

| Feature | API |
|---|---|
| Messages, ACKs, calling requests, monitor | `RX.DIRECTED` |
| Last heard, grid | `RX.SPOT`, `RX.DIRECTED` (GRID) |
| Send | `TX.SEND_MESSAGE` |
| Queued | `TX.GET_QUEUE_DEPTH` |
| Stop | `RIG.TX_HALT` |
| TX light | `RIG.PTT`, `TX.FRAME` |
| Band | `RIG.FREQ`, `RIG.GET_FREQ` |
| Heartbeat button | `STATION.SET_JS8HB`, `STATION.SET_HB_TIMER`, `STATION.SET_HB_INTERVAL` |
| Contacts-only replies | `STATION.SET_AUTOREPLY_CONFIRMATION`, `STATION.AUTOREPLY_CONFIRM_REQUEST` / `RESPONSE` |
| Groups | `STATION.SET_GROUPS` |
| Relays | `RELAY>CALL>TEXT`, `QUERY CALL CALL?` (in `TX.SEND_MESSAGE`) |
| Mail | `QUERY MSGS`, `QUERY MSG <id>`, `MSG TO:CALL` (in `TX.SEND_MESSAGE`) |
| Startup state | `STATION.GET_CONFIG`, `RX.GET_CALL_ACTIVITY` |
| JS8Call needs attention | `WINDOW.GET_DIALOGS` (our patch), `WINDOW.RAISE` |
| Quit | `WINDOW.CLOSE` (our patch) |

On/off values are sent as the strings `"true"` / `"false"`.

## Later

Templates, alerts, signal history, contact
sharing, export, LAN web view.
