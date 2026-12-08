"""JS8 Direct main window (GTK 4.8, libadwaita 1.2: what Debian 12 ships)."""
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from . import grid as gridmod  # noqa: E402
from .api import JS8Client  # noqa: E402
from .engine import Engine, base_call  # noqa: E402
from .mapview import MapView, _ago  # noqa: E402
from .store import Store  # noqa: E402

QUICK = ["SNR?", "STATUS?", "HEARING?", "QSL?", "73"]
REPLY_LABELS = {"contacts": "Replies: contacts", "everyone": "Replies: everyone", "off": "Replies: off"}
REPLY_NEXT = {"contacts": "everyone", "everyone": "off", "off": "contacts"}

CSS = b"""
.bubble { border-radius: 10px; padding: 6px 10px; }
.bubble-in { background: alpha(@window_fg_color, 0.07); }
.bubble-out { background: alpha(@accent_bg_color, 0.22); }
.meta { font-size: 0.85em; opacity: 0.7; }
.section { font-size: 0.85em; opacity: 0.6; margin: 10px 10px 2px 10px; }
.tx-on { color: @error_color; font-weight: bold; }
.request { background: alpha(@warning_bg_color, 0.25); }
.chip { border: 1px solid alpha(@window_fg_color, 0.2); border-radius: 6px; padding: 2px 8px; }
.relay { background: alpha(@accent_bg_color, 0.12); border-radius: 6px; }
.attention { background: alpha(@warning_bg_color, 0.35); border-radius: 6px; }
"""


def _fmt_time(utc):
    return time.strftime("%H:%M", time.localtime(utc))


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="JS8 Direct")
        self.set_default_size(1000, 680)
        self.app = app
        self.current = None
        self._refresh_pending = set()
        self._refresh_scheduled = False

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(root)
        self.set_content(self.toasts)
        root.append(self._header())

        self.offline = Gtk.Revealer()
        lbl = Gtk.Label(label="Waiting for JS8Call…", margin_top=4, margin_bottom=4)
        lbl.add_css_class("dim-label")
        self.offline.set_child(lbl)
        root.append(self.offline)

        # JS8Call has a message box open (sound or rig error, ...)
        self.attention = Gtk.Revealer()
        bar = Gtk.Box(spacing=8, margin_start=12, margin_end=8, margin_top=4, margin_bottom=4)
        bar.add_css_class("attention")
        bar.append(Gtk.Image.new_from_icon_name("dialog-warning-symbolic"))
        self.attention_lbl = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        bar.append(self.attention_lbl)
        show = Gtk.Button(label="Show JS8Call", valign=Gtk.Align.CENTER)
        show.connect("clicked", lambda _b: self.app.engine.show_js8call())
        bar.append(show)
        self.attention.set_child(bar)
        root.append(self.attention)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.stack.add_named(self._chat_page(), "chat")
        self.stack.add_named(self._map_page(), "map")
        root.append(self.stack)
        root.append(self._monitor_bar())

        self.refresh_all()

    # header -----------------------------------------------------------------
    def _header(self):
        hb = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title="JS8 Direct", subtitle="")
        hb.set_title_widget(self.title)

        self.settings_btn = Gtk.Button(icon_name="emblem-system-symbolic", tooltip_text="Settings")
        self.settings_btn.connect("clicked", lambda *_: self.open_settings())
        hb.pack_end(self.settings_btn)

        self.map_btn = Gtk.ToggleButton(icon_name="mark-location-symbolic", tooltip_text="Contacts map")
        self.map_btn.connect("toggled", self._on_map_toggled)
        hb.pack_end(self.map_btn)

        self.stop_btn = Gtk.Button(label="Stop", tooltip_text="Stop transmitting now")
        self.stop_btn.connect("clicked", lambda *_: self.app.engine.stop_tx())
        hb.pack_end(self.stop_btn)

        self.tx_label = Gtk.Label(label="RX")
        hb.pack_end(self.tx_label)

        self.reply_btn = Gtk.Button(tooltip_text="Who gets automatic replies (SNR?, STATUS?, ...)")
        self.reply_btn.connect("clicked", self._on_reply_clicked)
        hb.pack_start(self.reply_btn)

        self.hb_btn = Gtk.ToggleButton(
            tooltip_text="Heartbeat: tells listeners you are on the air and announces your grid")
        self._hb_handler = self.hb_btn.connect("toggled", self._on_hb_toggled)
        hb.pack_start(self.hb_btn)
        return hb

    def _on_reply_clicked(self, *_):
        s = self.app.store
        s.put("reply_mode", REPLY_NEXT[s.get("reply_mode")])
        self.app.engine.apply_settings()
        self.refresh_header()

    def _on_hb_toggled(self, btn):
        self.app.engine.set_heartbeat(btn.get_active())
        self.refresh_header()

    def _on_map_toggled(self, btn):
        if btn.get_active():
            self.mapview.refresh()
            self._refresh_map_filters()
            self.stack.set_visible_child_name("map")
        else:
            self.stack.set_visible_child_name("chat")

    def show_chat(self):
        self.map_btn.set_active(False)

    # chat page ----------------------------------------------------------------
    def _chat_page(self):
        paned = Gtk.Paned(position=240, shrink_start_child=False, resize_start_child=False)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar.add_css_class("navigation-sidebar")
        self.sidebar.connect("row-activated", self._on_side_row)
        sc.set_child(self.sidebar)
        side.append(sc)
        btns = Gtk.Box(spacing=6, margin_start=8, margin_end=8, margin_top=6, margin_bottom=8)
        b1 = Gtk.Button(label="Add contact", hexpand=True)
        b1.connect("clicked", lambda *_: self.add_contact_dialog())
        b2 = Gtk.Button(label="Add group", hexpand=True)
        b2.connect("clicked", lambda *_: self.add_group_dialog())
        btns.append(b1)
        btns.append(b2)
        side.append(btns)
        paned.set_start_child(side)

        body = Gtk.Box()
        self.conv_stack = Gtk.Stack(hexpand=True)
        empty = Adw.StatusPage(icon_name="mail-send-symbolic", title="Pick a contact or group",
                               description="Messages go only to contacts and groups you add.")
        self.conv_stack.add_named(empty, "empty")
        self.conv_stack.add_named(self._conversation(), "conv")
        body.append(self.conv_stack)

        self.details = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT)
        self.details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, width_request=220,
                                   margin_start=12, margin_end=12, margin_top=12)
        self.details.set_child(self.details_box)
        body.append(self.details)
        paned.set_end_child(body)
        return paned

    def _conversation(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        top = Gtk.Box(margin_start=8, margin_end=8, margin_top=6, margin_bottom=6)
        self.conv_title = Gtk.Button(halign=Gtk.Align.START, tooltip_text="Show details")
        self.conv_title.add_css_class("flat")
        self.conv_title.connect("clicked", self._toggle_details)
        top.append(self.conv_title)
        box.append(top)
        box.append(Gtk.Separator())

        self.msg_scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.msg_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                                margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        self.msg_scroll.set_child(self.msg_list)
        box.append(self.msg_scroll)

        # relay suggestion: shown when a contact hasn't been heard lately
        self.relay = Gtk.Revealer()
        rb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                     margin_start=8, margin_end=8, margin_top=4)
        rb.add_css_class("relay")
        self.relay_lbl = Gtk.Label(xalign=0, wrap=True, margin_start=8, margin_end=8, margin_top=6)
        rb.append(self.relay_lbl)
        self.relay_btns = Gtk.Box(spacing=6, halign=Gtk.Align.END, margin_end=4, margin_bottom=4)
        rb.append(self.relay_btns)
        self.relay.set_child(rb)
        box.append(self.relay)

        self.quick = Gtk.Box(spacing=6, margin_start=8, margin_end=8, margin_top=4)
        for q in QUICK:
            b = Gtk.Button(label=q)
            b.add_css_class("flat")
            b.connect("clicked", lambda _b, q=q: self._send(q))
            self.quick.append(b)
        self.mail_btn = Gtk.Button(label="MAIL?", tooltip_text="Ask this station if it holds mail for you")
        self.mail_btn.add_css_class("flat")
        self.mail_btn.connect("clicked", lambda _b: self.app.engine.check_mail(self.current))
        self.quick.append(self.mail_btn)
        box.append(self.quick)

        row = Gtk.Box(spacing=6, margin_start=8, margin_end=8, margin_top=6, margin_bottom=8)
        self.to_chip = Gtk.Label()
        self.to_chip.add_css_class("chip")
        row.append(self.to_chip)
        self.entry = Gtk.Entry(hexpand=True)
        self.entry.connect("activate", lambda *_: self._send(self.entry.get_text()))
        row.append(self.entry)
        send = Gtk.Button(label="Send")
        send.add_css_class("suggested-action")
        send.connect("clicked", lambda *_: self._send(self.entry.get_text()))
        row.append(send)
        box.append(row)
        return box

    def _send(self, text):
        if not self.current or not text.strip():
            return
        if self.app.engine.send_text(self.current, text):
            self.entry.set_text("")

    def _on_side_row(self, lb, row):
        name = getattr(row, "conv", None)
        if name:
            self.open_conversation(name)

    def open_conversation(self, name):
        self.current = name
        self.app.store.mark_read(name)
        self.details.set_reveal_child(False)
        self.conv_stack.set_visible_child_name("conv")
        self.refresh_conversation()
        self.refresh_sidebar()
        self.entry.grab_focus()

    def _toggle_details(self, *_):
        if self.current and not self.current.startswith("@"):
            self.refresh_details()
            self.details.set_reveal_child(not self.details.get_reveal_child())

    # map page ----------------------------------------------------------------
    def _map_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        bar = Gtk.Box(spacing=6, margin_start=8, margin_end=8, margin_top=6, margin_bottom=6)
        t = Gtk.Label(label="Contacts map", xalign=0, hexpand=True)
        t.add_css_class("heading")
        bar.append(t)
        self.map_filters = Gtk.Box(spacing=6)
        bar.append(self.map_filters)
        back = Gtk.Button(label="Back to chat")
        back.connect("clicked", lambda *_: self.show_chat())
        bar.append(back)
        box.append(bar)
        self.mapview = MapView(self.app)
        box.append(self.mapview)
        return box

    def _refresh_map_filters(self):
        child = self.map_filters.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.map_filters.remove(child)
            child = nxt
        groups = self.app.store.groups()
        if not groups:
            return
        first = None
        for name in [None] + groups:
            b = Gtk.ToggleButton(label=name or "All", active=(name == self.mapview.filter_group))
            if first:
                b.set_group(first)
            else:
                first = b
            b.connect("toggled", self._on_map_filter, name)
            self.map_filters.append(b)

    def _on_map_filter(self, btn, name):
        if btn.get_active():
            self.mapview.filter_group = name
            self.mapview.refresh()

    # monitor -----------------------------------------------------------------
    def _monitor_bar(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.monitor_reveal = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        sc = Gtk.ScrolledWindow(min_content_height=160, max_content_height=220,
                                hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.monitor_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        sc.set_child(self.monitor_list)
        self.monitor_reveal.set_child(sc)
        box.append(Gtk.Separator())
        box.append(self.monitor_reveal)
        self.monitor_btn = Gtk.ToggleButton(halign=Gtk.Align.START, margin_start=6,
                                            margin_top=2, margin_bottom=2)
        self.monitor_btn.add_css_class("flat")
        self.monitor_btn.connect("toggled", lambda b: self.monitor_reveal.set_reveal_child(b.get_active()))
        box.append(self.monitor_btn)
        return box

    # dialogs -----------------------------------------------------------------
    def add_contact_dialog(self, call=""):
        d = Adw.MessageDialog(transient_for=self, heading="Add contact",
                              body="Only contacts can message you and get automatic replies.")
        grid_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        e_call = Gtk.Entry(placeholder_text="Callsign", text=call)
        e_label = Gtk.Entry(placeholder_text="Name or role, like Net control")
        e_grid = Gtk.Entry(placeholder_text="Grid, like FN42 (optional)")
        for e in (e_call, e_label, e_grid):
            grid_box.append(e)
        d.set_extra_child(grid_box)
        d.add_response("cancel", "Cancel")
        d.add_response("add", "Add")
        d.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)

        def done(dlg, resp):
            c = base_call(e_call.get_text().strip())
            if resp == "add" and c:
                g = gridmod.normalize(e_grid.get_text())
                if c in self.app.engine.requests:
                    self.app.engine.accept_request(c, e_label.get_text().strip())
                    if g:
                        self.app.store.db.execute("UPDATE contacts SET grid=?, grid_typed=1 WHERE call=?", (g, c))
                        self.app.store.db.commit()
                else:
                    self.app.store.add_contact(c, e_label.get_text().strip(), g)
                    self.app.engine.contact_added(c)
                self.app.engine.apply_settings()
                self.refresh_all()
                self.open_conversation(c)
        d.connect("response", done)
        d.present()

    def add_group_dialog(self):
        d = Adw.MessageDialog(transient_for=self, heading="Add group",
                              body="Group names start with @, like @MYTEAM. You will see and save its messages.")
        e = Gtk.Entry(placeholder_text="@MYTEAM", text="@")
        d.set_extra_child(e)
        d.add_response("cancel", "Cancel")
        d.add_response("add", "Add")
        d.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)

        def done(dlg, resp):
            name = e.get_text().strip().upper()
            if resp == "add" and len(name) > 1:
                if not name.startswith("@"):
                    name = "@" + name
                self.app.store.add_group(name[:9])
                self.app.engine.apply_settings()
                self.refresh_all()
                self.open_conversation(name[:9])
        d.connect("response", done)
        d.present()

    def remove_dialog(self, name):
        is_group = name.startswith("@")
        d = Adw.MessageDialog(transient_for=self, heading="Remove %s?" % name,
                              body="Keep the saved messages, or delete them too? Deleting can't be undone.")
        d.add_response("cancel", "Cancel")
        d.add_response("delete", "Delete messages")
        d.add_response("keep", "Keep messages")
        d.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("keep")

        def done(dlg, resp):
            if resp in ("keep", "delete"):
                if is_group:
                    self.app.store.remove_group(name, resp == "delete")
                else:
                    self.app.store.remove_contact(name, resp == "delete")
                self.app.engine.apply_settings()
                self.current = None
                self.details.set_reveal_child(False)
                self.conv_stack.set_visible_child_name("empty")
                self.refresh_all()
        d.connect("response", done)
        d.present()

    def open_settings(self):
        s = self.app.store
        win = Adw.PreferencesWindow(transient_for=self, modal=True, search_enabled=False)
        page = Adw.PreferencesPage()
        grp = Adw.PreferencesGroup(title="On the air")
        hb_row = Adw.ActionRow(title="Heartbeat interval", subtitle="Minutes between heartbeats")
        hb_spin = Gtk.SpinButton.new_with_range(5, 120, 5)
        hb_spin.set_value(int(s.get("hb_interval")))
        hb_spin.set_valign(Gtk.Align.CENTER)
        hb_row.add_suffix(hb_spin)
        grp.add(hb_row)
        modes = ["contacts", "everyone", "off"]
        reply_row = Adw.ComboRow(title="Automatic replies",
                                 model=Gtk.StringList.new(["Contacts only", "Everyone", "Off"]))
        reply_row.set_selected(modes.index(s.get("reply_mode")))
        grp.add(reply_row)
        page.add(grp)
        grp2 = Adw.PreferencesGroup(title="Groups", description="Add and remove groups from the main screen.")
        for g in s.groups():
            r = Adw.ActionRow(title=g)
            rm = Gtk.Button(label="Remove", valign=Gtk.Align.CENTER)
            rm.connect("clicked", lambda _b, g=g: (win.close(), self.remove_dialog(g)))
            r.add_suffix(rm)
            grp2.add(r)
        page.add(grp2)
        grp3 = Adw.PreferencesGroup(title="Connection")
        port_row = Adw.ActionRow(title="JS8Call API port", subtitle="Takes effect after restart")
        port_spin = Gtk.SpinButton.new_with_range(1024, 65535, 1)
        port_spin.set_value(int(s.get("api_port")))
        port_spin.set_valign(Gtk.Align.CENTER)
        port_row.add_suffix(port_spin)
        grp3.add(port_row)
        js8_row = Adw.ActionRow(title="JS8Call window",
                                subtitle="Waterfall, audio levels and JS8Call's own settings")
        js8_btn = Gtk.Button(label="Show JS8Call", valign=Gtk.Align.CENTER)
        js8_btn.connect("clicked", lambda _b: self.app.engine.show_js8call())
        js8_row.add_suffix(js8_btn)
        grp3.add(js8_row)
        page.add(grp3)
        win.add(page)

        def closed(*_):
            s.put("hb_interval", int(hb_spin.get_value()))
            s.put("reply_mode", modes[reply_row.get_selected()])
            s.put("api_port", int(port_spin.get_value()))
            self.app.engine.apply_settings()
            self.refresh_header()
            return False
        win.connect("close-request", closed)
        win.present()

    # refresh -----------------------------------------------------------------
    def changed(self, what):
        if what.startswith("notice:"):
            self.toasts.add_toast(Adw.Toast(title=what[len("notice:"):], timeout=4))
            return
        self._refresh_pending.add(what)
        if not self._refresh_scheduled:
            self._refresh_scheduled = True
            GLib.idle_add(self._do_refresh)

    def _do_refresh(self):
        pending, self._refresh_pending = self._refresh_pending, set()
        self._refresh_scheduled = False
        if pending & {"station", "tx", "connection"}:
            self.refresh_header()
        if any(p.startswith("conv:") for p in pending) or pending & {"contacts", "requests", "mail"}:
            self.refresh_sidebar()
        if self.current and pending & {"links", "contacts"}:
            self.refresh_relay()
        if self.current and ("conv:" + self.current in pending or "conv:*" in pending):
            self.app.store.mark_read(self.current)
            self.refresh_conversation()
        if pending & {"contacts", "links"} and self.details.get_reveal_child():
            self.refresh_details()
        if "monitor" in pending:
            self.refresh_monitor()
        if pending & {"dialogs", "connection"}:
            self.refresh_attention()
        if pending & {"contacts", "station"} and self.stack.get_visible_child_name() == "map":
            self.mapview.refresh()
        return False

    def refresh_all(self):
        self.refresh_header()
        self.refresh_sidebar()
        self.refresh_monitor()
        if self.current:
            self.refresh_conversation()

    def refresh_attention(self):
        d = self.app.engine.dialogs
        if d:
            first = d[0]
            text = first["TEXT"] or first["TITLE"]
            if first["INFO"]:
                text += ": " + first["INFO"]
            more = " (and %d more)" % (len(d) - 1) if len(d) > 1 else ""
            self.attention_lbl.set_label("JS8Call needs attention. %s%s" % (text, more))
        self.attention.set_reveal_child(bool(d))

    def refresh_header(self):
        e, s = self.app.engine, self.app.store
        self.offline.set_reveal_child(not e.connected)
        parts = [p for p in (e.mycall, e.mygrid) if p]
        if e.dial:
            parts.append("%.3f MHz" % (e.dial / 1e6))
        self.title.set_subtitle(" · ".join(parts))
        self.reply_btn.set_label(REPLY_LABELS[s.get("reply_mode")])
        hb_on = s.get("hb_on") == "1"
        self.hb_btn.handler_block(self._hb_handler)
        self.hb_btn.set_active(hb_on)
        self.hb_btn.handler_unblock(self._hb_handler)
        self.hb_btn.set_label("HB %sm" % s.get("hb_interval") if hb_on else "HB off")
        if e.ptt or e.depth:
            self.stop_btn.add_css_class("destructive-action")
        else:
            self.stop_btn.remove_css_class("destructive-action")
        if e.ptt:
            self.tx_label.set_label("TX")
            self.tx_label.add_css_class("tx-on")
        else:
            self.tx_label.set_label("RX" if not e.depth else "RX · %d waiting" % e.depth)
            self.tx_label.remove_css_class("tx-on")

    def refresh_sidebar(self):
        e, s = self.app.engine, self.app.store
        sel = self.current
        self.sidebar.remove_all() if hasattr(self.sidebar, "remove_all") else self._clear(self.sidebar)
        now = time.time()

        def section(text):
            r = Gtk.ListBoxRow(activatable=False, selectable=False)
            lbl = Gtk.Label(label=text, xalign=0)
            lbl.add_css_class("section")
            r.set_child(lbl)
            self.sidebar.append(r)

        def conv_row(name, title, subtitle, unread):
            r = Gtk.ListBoxRow()
            r.conv = name
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4)
            top = Gtk.Box(spacing=6)
            t = Gtk.Label(label=title, xalign=0, hexpand=True, ellipsize=3)
            top.append(t)
            if unread:
                u = Gtk.Label(label=str(unread))
                u.add_css_class("accent")
                top.append(u)
            box.append(top)
            if subtitle:
                st = Gtk.Label(label=subtitle, xalign=0, ellipsize=3)
                st.add_css_class("meta")
                box.append(st)
            r.set_child(box)
            self.sidebar.append(r)
            if name == sel:
                self.sidebar.select_row(r)

        def unread(name):
            if name == self.current:
                return 0
            return s.unread_since(name, s.last_read(name))

        if e.requests:
            section("Calling you")
            for call, items in reversed(list(e.requests.items())):
                text = items[-1][0]
                via = items[-1][3] if len(items[-1]) > 3 else ""
                if via.startswith("mail:"):
                    head = "%s left mail at %s" % (call, via[5:])
                elif via:
                    head = "%s is calling via %s" % (call, via)
                else:
                    head = "%s is calling" % call
                r = Gtk.ListBoxRow(activatable=False, selectable=False)
                r.add_css_class("request")
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4)
                box.append(Gtk.Label(label=head, xalign=0))
                if text:
                    q = Gtk.Label(label=text, xalign=0, wrap=True)
                    q.add_css_class("meta")
                    box.append(q)
                bb = Gtk.Box(spacing=6)
                a = Gtk.Button(label="Add")
                a.connect("clicked", lambda _b, c=call: self.add_contact_dialog(c))
                i = Gtk.Button(label="Ignore")
                i.add_css_class("flat")
                i.connect("clicked", lambda _b, c=call: e.ignore_request(c))
                bb.append(a)
                bb.append(i)
                box.append(bb)
                r.set_child(box)
                self.sidebar.append(r)

        if e.mail:
            section("Mail waiting")
            for box_call, m in reversed(list(e.mail.items())):
                r = Gtk.ListBoxRow(activatable=False, selectable=False)
                r.add_css_class("request")
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4)
                n = 1 + (m["more"] or 0)
                box.append(Gtk.Label(label="%s has %s for you" % (
                    box_call, "mail" if n == 1 else "%d messages" % n), xalign=0))
                bb = Gtk.Box(spacing=6)
                pu = Gtk.Button(label="Pick up")
                pu.connect("clicked", lambda _b, c=box_call: e.pickup(c))
                bb.append(pu)
                box.append(bb)
                r.set_child(box)
                self.sidebar.append(r)

        groups = s.groups()
        if groups:
            section("Groups")
            for g in groups:
                conv_row(g, g, None, unread(g))
        contacts = s.contacts()
        if contacts:
            section("Contacts")
            for c in contacts:
                title = c["call"] + ("  " + c["label"] if c["label"] else "")
                sub = []
                if c["last_heard"]:
                    sub.append(_ago(now - c["last_heard"]))
                    if c["snr"] is not None:
                        sub.append("%+d dB" % c["snr"])
                conv_row(c["call"], title, " · ".join(sub) or None, unread(c["call"]))

    def _clear(self, box):
        child = box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def refresh_conversation(self):
        name = self.current
        s = self.app.store
        is_group = name.startswith("@")
        c = None if is_group else s.contact(name)
        title = name + (" · " + c["label"] if c and c["label"] else "")
        self.conv_title.set_label(title)
        e = self.app.engine
        route = None if is_group else e.route.get(name)
        box = None if is_group else e.mailbox.get(name)
        self.to_chip.set_label("To: %s" % name + (" via %s" % route if route else "")
                               + (" (mail at %s)" % box if box else ""))
        self.entry.set_placeholder_text("Message %s" % name)
        self.mail_btn.set_visible(not is_group)
        self.refresh_relay()
        self._clear(self.msg_list)
        for m in s.messages(name):
            out = m["direction"] == "out"
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        halign=Gtk.Align.END if out else Gtk.Align.START)
            b.add_css_class("bubble")
            b.add_css_class("bubble-out" if out else "bubble-in")
            meta = []
            if not out and is_group:
                meta.append(m["sender"])
            meta.append(_fmt_time(m["utc"]))
            if not out and m["snr"] is not None:
                meta.append("%+d dB" % m["snr"])
            via = m["via"] or ""
            if not out and via:
                meta.append("mail held by " + via[5:] if via.startswith("mail:") else "via " + via)
            ml = Gtk.Label(label=" · ".join(meta), xalign=0)
            ml.add_css_class("meta")
            if not out:
                b.append(ml)
            t = Gtk.Label(label=m["text"], xalign=0, wrap=True, selectable=True, max_width_chars=60)
            b.append(t)
            if out:
                st = m["status"]
                heard = [h for h in m["heard_by"].split(",") if h]
                if heard:
                    st = "Heard by " + ", ".join(heard)
                elif st == "queued":
                    st = "Queued"
                elif st == "auto":
                    st = "Automatic reply"
                elif st == "sent":
                    st = "Sent"
                elif st == "held":
                    st = "Held"
                elif st == "picked up":
                    st = "Picked up"
                if via:
                    where = ("left at %s" % via[5:]) if via.startswith("mail:") else ("via %s" % via)
                    st = where + " · " + (st or "")
                ml.set_label(_fmt_time(m["utc"]) + (" · " + st.rstrip(" ·") if st else ""))
                b.append(ml)
            self.msg_list.append(b)
        GLib.idle_add(self._scroll_bottom)

    def refresh_relay(self):
        """Relay suggestion line for the open contact."""
        e = self.app.engine
        name = self.current
        info = e.relay_info(name) if name and not name.startswith("@") else None
        self._clear(self.relay_btns)
        if not info or not (info["stale"] or info["route"] or info["mailbox"]):
            self.relay.set_reveal_child(False)
            return

        def btn(label, cb, suggested=False):
            b = Gtk.Button(label=label)
            if suggested:
                b.add_css_class("suggested-action")
            b.connect("clicked", lambda _b: cb())
            self.relay_btns.append(b)

        def sig(leg):
            parts = []
            if leg["snr"] is not None:
                parts.append("%+d" % leg["snr"])
            parts.append(_ago(time.time() - leg["utc"]) + " ago")
            return ", ".join(parts)

        heard = ("Not heard for %s." % _ago(info["ago"])) if info["ago"] is not None else "Not heard yet."
        boxes = info["mailboxes"]
        if info["mailbox"]:
            text = "Leaving mail at %s. %s gets it when they check in there." % (info["mailbox"], name)
            btn("Send direct", lambda: e.set_mailbox(name, None))
        elif info["route"]:
            text = "Sending via %s." % info["route"]
            btn("Send direct", lambda: e.set_route(name, None))
        elif info["options"]:
            o = info["options"][0]
            r = o["call"]
            t = o["to_target"]
            a = o["to_relay"]
            # reverse: only heard the other way round (HF paths can be one way)
            to_t = ("%s hears them" if t["reverse"] else "They hear %s") % r
            to_r = ("You hear %s" if a["reverse"] else "%s hears you") % r
            text = "%s %s (%s). %s (%s)." % (heard, to_t, sig(t), to_r, sig(a))
            if len(info["options"]) > 1:
                text += " Also: " + ", ".join(x["call"] for x in info["options"][1:]) + "."
            btn("Send via %s" % r, lambda: e.set_route(name, r), suggested=True)
            btn("Ask %s first" % r, lambda: e.ask_relay(r, name))
            if boxes:
                m = boxes[0]["call"]
                btn("Leave at %s" % m, lambda: e.set_mailbox(name, m))
        elif boxes:
            m = boxes[0]["call"]
            text = "%s No relay now. %s has been in touch with them; it can hold mail." % (heard, m)
            btn("Leave at %s" % m, lambda: e.set_mailbox(name, m), suggested=True)
            btn("Ask contacts", lambda: e.ask_around(name))
        else:
            text = "%s No known relay yet." % heard
            btn("Ask contacts", lambda: e.ask_around(name))
        self.relay_lbl.set_label(text)
        self.relay.set_reveal_child(True)

    def _scroll_bottom(self):
        adj = self.msg_scroll.get_vadjustment()
        adj.set_value(adj.get_upper())
        return False

    def refresh_details(self):
        self._clear(self.details_box)
        name = self.current
        c = self.app.store.contact(name) if name else None
        if not c:
            return
        e = self.app.engine
        h = Gtk.Label(label=c["call"], xalign=0)
        h.add_css_class("title-3")
        self.details_box.append(h)

        def row(label, value):
            lb = Gtk.Label(label=label, xalign=0, margin_top=8)
            lb.add_css_class("meta")
            self.details_box.append(lb)
            self.details_box.append(Gtk.Label(label=value, xalign=0, wrap=True))
        if c["label"]:
            row("Name", c["label"])
        if c["grid"]:
            row("Grid", c["grid"])
            if e.mygrid:
                d = gridmod.describe(e.mygrid, c["grid"])
                if d:
                    row("Distance", d)
        if c["last_heard"]:
            v = _ago(time.time() - c["last_heard"])
            if c["snr"] is not None:
                v += " · %+d dB" % c["snr"]
            row("Last heard", v)
        def link_list(items):
            out = []
            for call, v in items[:6]:
                bits = [call]
                if v["snr"] is not None:
                    bits.append("%+d" % v["snr"])
                bits.append(_ago(time.time() - v["utc"]))
                out.append(" ".join(bits))
            return "\n".join(out)
        me = base_call(e.mycall)
        hears = [(b, v) for b, v in e.links.hears(name) if b != me]
        heard_by = [(a, v) for a, v in e.links.heard_by(name) if a != me]
        if hears:
            row("Hears", link_list(hears))
        if heard_by:
            row("Heard by", link_list(heard_by))
        rm = Gtk.Button(label="Remove contact", margin_top=16)
        rm.add_css_class("flat")
        rm.connect("clicked", lambda *_: self.remove_dialog(name))
        self.details_box.append(rm)

    def refresh_monitor(self):
        e = self.app.engine
        n = len(e.monitor)
        self.monitor_btn.set_visible(n > 0)
        calls = {m["from"] for m in e.monitor}
        self.monitor_btn.set_label("Background: %d messages, %d stations" % (n, len(calls)))
        self._clear(self.monitor_list)
        for m in list(e.monitor)[-100:][::-1]:
            r = Gtk.Box(spacing=8, margin_start=10, margin_end=10, margin_top=2, margin_bottom=2)
            txt = "%s  %s → %s  %s" % (_fmt_time(m["utc"]), m["from"], m["to"], m["text"])
            r.append(Gtk.Label(label=txt, xalign=0, hexpand=True, ellipsize=3))
            if not self.app.store.contact(m["from"]):
                b = Gtk.Button(label="Add to contacts")
                b.add_css_class("flat")
                b.connect("clicked", lambda _b, c=m["from"]: self.add_contact_dialog(c))
                r.append(b)
            self.monitor_list.append(r)


class App(Adw.Application):
    def __init__(self, host, port, profile="", log=""):
        app_id = "io.github.js8direct.JS8Direct" + ("." + profile if profile else "")
        super().__init__(application_id=app_id)
        self.host, self.port = host, port
        self.profile = profile
        self.log = open(log, "a", buffering=1) if log else None
        self.store = Store(profile=profile)
        self.window = None
        self.client = None
        self.engine = None

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        from gi.repository import Gdk
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        port = self.port or int(self.store.get("api_port"))
        self.engine = Engine(self.store, self._send, self._changed)
        self.window = Window(self)
        if self.profile:
            self.window.set_title("JS8 Direct (%s)" % self.profile)
        self.client = JS8Client(self.host, port, self._incoming, self._connection)
        GLib.timeout_add_seconds(3, self.engine.poll)
        GLib.timeout_add_seconds(60, self._tick)
        self.window.present()

    def _incoming(self, msg):
        if self.log:
            import json
            self.log.write("%.3f IN  %s\n" % (time.time(), json.dumps(msg)))
        self.engine.handle(msg)
        return False

    def _send(self, mtype, value="", **params):
        if self.log:
            import json
            self.log.write("%.3f OUT %s\n" % (time.time(), json.dumps(
                {"type": mtype, "value": value, "params": params})))
        if self.client:
            self.client.send(mtype, value, **params)

    def _connection(self, up):
        self.engine.on_connection(up)
        return False

    def _changed(self, what):
        if self.window:
            self.window.changed(what)

    def _tick(self):
        if self.window:
            self.window.refresh_sidebar()
        return True

    def open_conversation(self, name):
        self.window.open_conversation(name)

    def show_chat(self):
        self.window.show_chat()

    def do_shutdown(self):
        if self.client:
            self.client.send("WINDOW.CLOSE")  # JS8Call closes with us
            self.client.close()
        Adw.Application.do_shutdown(self)
