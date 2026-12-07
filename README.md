# JS8 Direct

A simple JS8 chat app for known contacts and groups. Built for EmComm Tools
(Debian 12, GNOME). See [DESIGN.md](DESIGN.md).

## Install

On the ETC machine:

```
git clone https://github.com/mleo40/js8-direct.git
cd js8-direct
sudo ./install.sh
```

This installs JS8Call 3.0.3 (our Debian 12 build) to `/opt/js8call-3.0.3`,
JS8 Direct to `/opt/js8-direct`, the `js8-direct` command and an app grid
entry. ETC's JS8Call 2.2.0 is not touched.

JS8Call is not in git. `install.sh` downloads it (about 64 MB) from the
[js8call-3.0.3-deb12 release](https://github.com/mleo40/js8-direct/releases/tag/js8call-3.0.3-deb12)
and checks its SHA-256. It is skipped when already installed.

Offline: copy `js8call-3.0.3-deb12.tar.gz` next to `install.sh` first (or
`sudo ./install.sh --js8call FILE`).

Update: `git pull && sudo ./install.sh`

On a live session the install is gone after shutdown, like any live change.

Remove with `sudo ./install.sh --uninstall`. Contacts and chats in
`~/.local/share/js8-direct` are kept.

## Run

Start JS8 Direct from the app grid, or:

```
js8-direct          # starts JS8Call 3.0.3 ("Direct" instance, port 2443), then the app
js8-direct --mock   # no radio: a pretend JS8Call plays sample traffic
```

A callsign must be set first (`et-user`). `tools/seed_demo.py` adds demo
contacts and a group for trying `--mock`.

## Build

- `tools/build-js8call-deb12.sh` builds the JS8Call 3.0.3 bundle in a Debian 12 container.
  After a rebuild, upload it to the release and update `JS8CALL_SHA256` in `install.sh`.
- `tools/make-release.sh [js8call-3.0.3-deb12.tar.gz]` makes a one-file offline bundle in `dist/`.

## Files

- `~/.config/JS8Call - Direct.ini`: JS8Call 3.0.3 settings, copied from ETC's on first run
- `~/.local/share/js8-direct/js8-direct.db`: contacts, groups and saved chats

## License

GPL-3.0. See [LICENSE](LICENSE). JS8Call is also GPL-3.0; our build and its
patches are in `tools/` and `patches/`.
