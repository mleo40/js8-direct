# JS8 Direct

A simple JS8 chat app for known contacts and groups. Built for EmComm Tools
(Debian 12, GNOME). See [DESIGN.md](DESIGN.md).

## Needs

- JS8Call 3.0.3 built for Debian 12 in `/opt/js8call-3.0.3`
- GTK 4 and libadwaita Python bindings (already on ETC)

## Run

```
bin/js8-direct          # starts JS8Call 3.0.3 ("Direct" instance, port 2443), then the app
bin/js8-direct --mock   # no radio: a pretend JS8Call plays sample traffic
```

`tools/seed_demo.py` adds demo contacts and a group for trying `--mock`.

## Files

- `~/.config/JS8Call - Direct.ini`: JS8Call 3.0.3 settings, copied from ETC's on first run
- `~/.local/share/js8-direct/js8-direct.db`: contacts, groups and saved chats
