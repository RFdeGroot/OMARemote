# Code map

Where things live, so a change starts in the right file. Search by the names below
(`grep -n "function connect(" ui/Body.qml`); line numbers drift, names do not.

## Processes

```
omaremote (bin/omaremote, bash)          entry point: open, connect, toggle, quick, restart, adopt, window
 └ qs -p ui/boot  (Quickshell, QML)       the manager window: ui/Body.qml inside ui/boot/shell.qml
 └ qs -p ui/window                        a session's own or hotkey window: ui/SessionWindow.qml
omaremote-session (bin/omaremote-session, Python)
                                          every command the UI and the plugin run, and the detached
                                          supervisor that keeps one session alive
 └ omaremote-rdp / -vnc / -ssh / -gliff  the session processes (native/): a line protocol over a socket to
                                          RdpView, the frame in shared memory
```

## bin/omaremote-session (Python, one file)

Sections, in order (`# ------- <name>` lines):

| Section | What |
| --- | --- |
| store | `read_store` (`read`: bounded, for the window and the plugin; counts `STORE_MAX_*`, `store_counts`), `load_data`, `load_connections` (saved + quick), `resolve` (group inheritance), `mark_connected` |
| store edits | `store_transaction` (the one way connections.json is written: lock on `connections.json.lock`, `read_store`, the edit, `store_counts`, `store_text` (allow_nan off, then read back through the reader's own checks) + `store_write`: atomic, 0600, through a symlink that points at a file; `store_sweep` removes stale `.connections.json.*.tmp`), `store_op` (`store <op>`: one of `STORE_OPS` inside it), the ops `store_*` (`js_*` helpers: what JavaScript does with a value), `store_resolve`/`store_resolved` (`read resolved`: connections, trash, quick, `blank` per group), `store_command` (stdin: `STORE_OP_MAX_BYTES`, `STORE_STDIN_WAIT`, finite numbers only) |
| export, import and sync | `portable`, `merge` (guards: `LOCAL_KEYS`, `ADDRESS_KEYS`, `_signs_in_here`, tombstones), `HOST_RE`, `ID_RE`; `sync_folder` (`sync_peers` reads the folder with no lock held, then inside `store_transaction` the file is read again, this system's file written, the merge written), `import_file` and `import_foreign` (the same: they write the merge themselves, the command prints the report without `data`); budgets of a round: `SYNC_PEER*`, `SYNC_MAX_*`, `answer_json` + `limit_memory` (also import) |
| keyring | secret-tool calls, labels by id |
| scaling | monitor scale, desktop scale |
| hotkey windows | `toggle`, `place_window` (also `fullscreen_mode`: an RDP Fullscreen window is made fullscreen or maximised), `hide_window`, `hang_rect`/`hang_steps`/`show_hotkey` (hotkey windows hang from the top edge, placed in one batch before the slide), `terminal_tag`, `find_window` (`_hyprctl_json` via `capped_output`), `hypr_dispatch`, `hypr_hotkeys_sync`, `close_key` |
| Omarchy icon sets | `omarchy-icons` (`install_omarchy_icons`, once per manager start from ui/Body.qml): `share/omarchy-icons/<set>/` into `~/.config/omarchy/icons/<set>/` (only our own copies are replaced, hashes in `omarchy-icons.json`), then `omarchy icons set`; takes a checkout's fallback link (install.sh `link_icon`) out of Omarchy's way; `icon-mark` (`icon_mark`): the icon's highlight for Theme.qml `iconMark` |
| files over SFTP | `browse` (`open_folder`: FileManager1.ShowFolders over D-Bus, else xdg-open on a link named by id: a gvfs path names the host), `sftp_uri`, `unmount_files`, `mounted_files`, `restart_gvfs`, `files_after_session` |
| arguments | `build_args` (FreeRDP), `build_vnc_config`, `build_ssh_command` (and `build_ssh_config`: the terminal's font size, `terminal_font_override`/`terminal_theme_override` and, from Ghostty's config via `ghostty_settings`, `terminal_scroll`, `terminal_scrollback` and `terminal_ligatures`), `build_gliff_command`, `gateway_element`, `check_host`, `check_lines` |
| ssh keys and ~/.ssh/omaremote.conf | `ssh-keys`, the opt-in ssh config block |
| import from other clients | `parse_rdp`, `parse_remmina`, `parse_1remote`, `parse_ssh_config`, `scan_foreign` (status per entry: new, here, trashed, twice, invalid), `import_foreign` (adds only); bounds `IMPORT_MAX_*`, `_Problems` |
| kerberos | private krb5.conf, SRV lookup (Gio.Resolver); `canonical_host`/`launch_conn`: an RDP launch with a bare host name uses the full name the system resolver gives (2 s, `<host>.<suffix>` only), the saved connection and session record keep the saved name |
| session state | the runtime state files, `list_sessions` (newest `SESSIONS_MAX`, own ordinary log only) |
| supervisor | `main()`: the command switch (`if cmd == "…"`), launching and watching a session |

Commands (`omaremote-session <cmd>`; `run_bounded` caps what each one the window reads whole prints, `ANSWER_LIMITS`): read store list stop forget args export import sync pick ssh-keys
import-sources import-scan import-foreign ssh-config watch-folder system-name paths view float terminal-tag summon open-window toggle place
hide close-key browse unmount mounts restart-gvfs hotkeys hypr-hotkeys fullscreen center plugin-check
update-check focus monitor-scale terminal-glass secret, plus launch.

## ui/ (QML)

Singletons:

| File | What |
| --- | --- |
| Store.qml | connections.json, never written here: the view comes from `omaremote-session read resolved` (the FileViews only watch): `stored`, `connections` (resolved), `quickConnections`, `trashedConnections`, `blanks`/`blankIn`, credential sets, groups; every edit is `Store.run(op, args, done, failed)` (a queue, one `store <op>` at a time, one reload after the last, `done` after it; `failed` signal), plus the two plain toggles shown at once, `toggleFavourite` and `setUi`; `credentialAfterMove` previews the move rule for the editor |
| Sessions.qml | the running sessions (`omaremote-session list`), `launch`, `launchInTab`, `stop`, secrets, files over SFTP |
| Sync.qml | export/import, folder sync, the file pickers, import from other clients (`scanForeign`, `importPreview`, `applyForeign`) |
| Hotkeys.qml | hotkey windows and the Hyprland config they write |
| Updates.qml | the update check and `omaremote-update` |
| Keymap.qml | every key binding: the one table the keys, the keymap sheet and the hints read; the session keys (Settings › Keyboard: `session()`, `isHostKey`, `isSessionChord`) |
| Theme.qml | colours from Omarchy (`Commons.Color`), sizes; `glass` (see-through alpha, lifted text, a terminal's alpha), `ground(c)` for a region's background |
| Glass.qml | Omarchy's Window Opacity mode (glassy / transparent / opaque) from its toggle files, the default terminal's opacity and the blur brightness (`terminal-glass`); rereads on Hyprland's configreloaded and a theme switch |

The manager window:

| File | What |
| --- | --- |
| Body.qml | the window: state (`filter`, `query`, `selectedId`, `currentTab`), the list (`listed`, `shownWithQuick`), keys (`Keys.onPressed` → `runAction`), tabs (`openTabs` every session shown, `currentTab` the active pane; `showTab`, `closeTab` one pane, `closeWholeTab`, `popOut`, `adoptSession`, `openAnother`: a second SSH session, ctrl+shift+t; named by bin/omaremote-session `session_name`), SSH splits (`splits`, `tabGroups`, `splitPane`, `reconnectPane`, `focusPane`, `toggleZoom`; launches not yet listed: `pendingTabs`, `placePending`), the right-click and + menus (`openPaneMenu`, `openAddMenu`, `menuChosen`), editing (`startNew`, `startEdit`, `saveEdit`), quick connect (`openQuick`, `quickCardConnect`, `connectQuick`), groups, the IPC handler, `debugAction` (snapshot hook) |
| Sidebar.qml, SidebarRow.qml | library filters, groups, credential sets |
| ConnectionList.qml, ConnectionRow.qml | the list and one row |
| Detail.qml | the right-hand pane of the selected connection |
| Editor.qml, GroupEditor.qml, CredentialEditor.qml | the editors |
| SessionView.qml | one session, or one pane of a split (`current` has the keyboard, `shown` is on screen, `pane`: dimmed when not current, `splitKey`: Ghostty's keys): RdpView, an SSH tab's link preview and `openLink` (Format.js `openableLink`), an SSH tab's working directory (`view.workingDirectory` → `Sessions.setCwd`), an SSH tab's progress (ProgressStrip on `view.progressState`/`progressPercent`; `Sessions.progress` for the tab bar), an SSH tab's desktop notifications (`Sessions.desktopNotify`, Format.js `notifyAllowed`: Ghostty's limits; a click → `notificationClicked` → Body `showRunning`), an SSH tab's bell (`ringBell`/`stopRinging`: the window's alert, `Sessions.ringing`/`bellTitle` for the tab's 🔔, `Sessions.bellSound`), an SSH tab's find bar (`openSearch`/`closeSearch`, ctrl+shift+f; `view.search`/`searchStep`, `searchTotal`/`searchSelected`), an SSH tab's scrollbar (ScrollHint on the view's `scrollTotal`/`scrollOffset`/`scrollLength`, `scrollToRow`), the sign-in/certificate prompt, the ended panel, `chord()` (ctrl+alt keys) |
| SessionWindow.qml | a session's own or hotkey window; `wholeScreen` (Hyprland fullscreen: chrome hidden, the top edge slides in `connectionBar`) |
| ActionMenu.qml | the popup menu at the pointer: a terminal's right click (Body, SessionWindow) and the + |
| TabBar.qml, PinnedList.qml, StatusBar.qml | chrome (StatusBar: a Gliff tab's stats, a health dot and the facts that fit, a click opens the card; words in Format.js `parseStats`/`statsParts`/`statsRows`) |
| SettingsPanel.qml, KeymapSheet.qml | settings, the keymap sheet (?) |
| QuickConnectCard.qml, GroupPicker.qml, AboutCard.qml, ImportCard.qml | cards over the window (ImportCard: what an import from another client would add) |
| Input.qml, Check.qml, Segment.qml, ActionButton.qml, Glyph.qml, FormRow.qml, ScrollHint.qml, WheelScroll.qml, ProgressStrip.qml | small controls (WheelScroll: the wheel and touchpad on a pane that scrolls: touchpad 1:1, then an exponential glide like Chrome with a boost for a repeated flick, smooth 100 px wheel steps; ScrollHint: the slim overlay scrollbar on panes that scroll (a Flickable, or any pane in its own units: the SSH tab), shown while hovered or scrolling; Input wraps Omarchy's TextField; every text field is an Input, which never reads the clipboard by itself: PasteGuard) |
| js/Limits.js | the most characters each kind of field takes (`maximumLength: Limits.host`); the same as `LIMITS` in omaremote-session; `Limits.count`: how many connections, groups, … (`STORE_MAX_*`, `Store.full`); sources in docs/limits.md |
| js/Contrast.js | WCAG contrast; see-through grounds (Flea's material): `floor`, `inks`, `lift`, `worst` over a blurred/bare backdrop, washes and Hyprland's window fade |
| js/Splits.js | a split tab's panes as a tree: `split`, `remove`, `rects`, `dividers`, `setRatio`, `neighbour`, `nudge` |
| js/Format.js | pure helpers: `matches`, `quickSpec`, `ago`, labels, `sessionSpec`/`isSessionChord` |

## native/ (C++)

| Path | What |
| --- | --- |
| plugin/rdpview.cpp | the QML item drawing a session: frame, keys (`keyPressEvent`, chords for sent shortcuts), mouse, a terminal's menu (`contextMenu`, `copy`, `paste`), clipboard (`shareClipboard`, `sendClipboard` through clipread, `MaxClipBytes` both ways), cursor; `countUpload` (a `view-stats` line a second to the session, logged as `view:`); `FrameTexture` (one GPU texture per frame, updated only where `damage` lines say it changed; the software scene graph keeps Qt's whole-image texture) |
| plugin/yuvnode.cpp, plugin/shaders/yuv.* | Gliff pictures drawn from the decoder's dmabufs: EGL import, the shader converts (BT.709, Dual420 recombined); RdpView `addSurface`, `showSurfaces`, `updatePaintNode` |
| plugin/shortcutinhibit.cpp | keyboard-shortcuts-inhibit for Gliff tabs (`captureShortcuts`, release key in rdpview.cpp `keyPressEvent`) |
| plugin/clipread.cpp | `oma::watchClipboard`: wl-paste --watch, state only (a clear, or a copy while unfocused, takes back what the host was offered: `RdpView::clipboardChanged`, `withdrawClipboard`). `oma::readClipboard`: the only way the UI reads the clipboard (wl-paste in its own process, size and time limits); never `QClipboard::text()` (tests/test_clipboard.py checks) |
| plugin/pasteguard.cpp | `PasteGuard.guard` (cuts a field loose from clipboard changes), `paste` (wl-paste, 16 KiB, 2 s, one line; refused whole when it does not fit `maximumLength`) |
| plugin/notifier.cpp | `Notifier`: desktop notifications over D-Bus (a terminal's OSC 9/777: never on a command line, never markup: &, < and > as look-alikes in title and body, no C1 or bidirectional controls), `activated(key)` on a click, `close(key)`; tests/test_notify.py on a private bus with a stand-in server |
| rdp/main.cpp | FreeRDP client: `handle_line` (UI lines: key, mouse, focus, size), `rdp_scancode`; `log_stats` (a `stats:` log line a second while the picture changes) |
| rdp/gfxguard.cpp | `oma::guard_gfx`: wraps FreeRDP's RDPGFX CreateSurface (8192 a side, 2 GiB for all surfaces with their progressive tiles) and SurfaceToCache (128 MiB of cache, read back from gdi's entries); gfxguard-test.cpp = rdp-gfx-test |
| rdp/clip.cpp | the clipboard: `RdpClip` stands between gliff/clipboard.cpp (this side) and Windows' formats; `png_to_dib`, `dib_to_png`, names. rdp/clip-test.cpp: a server for tests/test_rdp_clip.py |
| rdp/realm.hpp | `oma::map_credentials` / `map_domain`: a domain typed in the sign-in prompt ("ACME") becomes the DNS realm ("acme.lan") from OMAREMOTE_KRB_REALMS (set by omaremote-session: `kerberos_candidates`, the realm then the resolv.conf search list); realm-test.cpp = rdp-realm-test (tests/test_session.py) |
| vnc/main.cpp | libvncclient client; `log_stats` (a `stats:` log line a second while the picture changes); `server_clipboard` (Gliff's rules for the server's text); a Region (`vncRegion`, checked by bin/omaremote-session `vnc_region`): `pick_crop` cuts it to the desktop, `malloc_framebuffer` decodes the whole desktop into `full`, `got_update` copies the part shown, `send_pointer` keeps the pointer on it |
| ssh/main.cpp | ssh in a pty + libghostty-vt terminal: `flush`/`draw_row` (rows painted off-screen, backgrounds then text then lines), `draw_symbol` (icons by Ghostty's rules), keys (`encode_key`, ghostty_keys.hpp), mouse, the right-click menu (`mouse_button`: `menu` lines when the program does not get the click; `copy`/`paste` lines in), selection (`mouse_button`/`mouse_move` through libghostty-vt's selection gesture: Ghostty's clicks, drags, autoscroll; `set_selection`)/copy, copy-on-select (`copy_on_select`: `primary` lines; `middle_click`: `want-primary`, answered by RdpView only after its own middle click), links (`link_at`, `url_around`: Ghostty's scheme URL pattern, OSC 8; `update_link`, `open-url`), focus (`focus`/`blur`: mode 1004, the hollow cursor), the color scheme (`cb_color_scheme`, `report_color_scheme`: CSI ? 996 n answered, mode 2031 told at once and at a theme switch; `Palette.dark` from colors.toml's mode), progress (`cb_progress`: OSC 9;4 to `progress` lines, said again to a view within 15 s), desktop notifications (`cb_notification`: OSC 9/777 to `notify` lines), the bell (`cb_bell`: `bell` lines with Ghostty's bell-features, at most every 100 ms; bin/omaremote-session `terminal_bell`), the cursor's blink (`show_cursor`, `blinked_off`: Ghostty's 600 ms; `cursorStyle`/`cursorBlink` from Ghostty's config, bin/omaremote-session `terminal_cursor`), the shell's directory (`cb_pwd`: OSC 7/9;9/1337, `cwd` lines out, for Browse files), search (libghostty-vt's search: `set_needle`, `search_pump` a slice a loop, `search_step`, `search_refresh`: `search-status` lines out, matches drawn in the Omarchy theme's accent: `Palette.accent` from colors.toml), scrollback (Ghostty's byte limit), the view's scrollbar (`send_scrollbar`: `scrollbar` lines out, `scroll-to` in) and scrolling (`wheel`/`steps`: Ghostty's scrollCallback, ×10 on a trackpad as its GTK app), zoom (`zoom_key`), the font (`resolve_families`: monospace from fontconfig's files as they are now, `check_fonts` follows fonts.conf, which omarchy-font-set writes), ligatures (`shape_run`: a run of ASCII in one style shaped by Qt/HarfBuzz, each glyph in its cell, not under the cursor; cached; bin/omaremote-session `terminal_ligatures`: off for Alacritty/foot, Ghostty's font-feature), Kitty graphics off; `start_ssh`/`run_ssh`, a lost connection tried again (`lost_words`, `transient_words`, `wait_serving`; exit 129/143 counts) |
| ssh/glyph_constraint.hpp | Ghostty's glyph constraints (Glyph.zig, cell.zig `constraintWidth`) ported; glyph_test.cpp = ssh-glyph-test with Ghostty's own cases |
| ghostty-vt/build.sh | downloads (sha256-checked) and builds libghostty-vt + Zig, pinned (also in packaging/arch/PKGBUILD; tests/test_packaging.py); gen_nerd_font.py turns Ghostty's nerd_font_tables.zig into ghostty_nerd_font.hpp |
| gliff/main.cpp | Gliff client (Omarchy desktops): `ssh … gliff-server --stdio` in pipes (`start_server`, reconnect with backoff), two H.264 decoders (VA-API or CPU; `kMaxStreamW/H` = what Hello asks for, `pick_format` refuses a picture larger than its StreamConfig before FFmpeg allocates), pictures as dmabufs when the UI says `gpu 1` (`show_gpu`, `export_surface`, `release`; never with a driver that `rebinds_surfaces`, video.hpp) or converted into shared memory, UI lines to Gliff input, `send_stats` (key=value words; a Ping a second, `on_pong`, `health`: noreply / congested / latency) |
| gliff/msg.hpp, cbor.hpp | Gliff's protocol v1 by hand (gliff-proto's msg.rs/frame.rs, clipboard messages); test.cpp = gliff-proto-test, its fixtures |
| gliff/video.hpp | `convert420` / `convert444` (Dual420 recombined on the fly), BT.709 into BGRX, per damaged rectangle, OpenMP |
| gliff/seat.cpp | the session process's own Wayland connection: keymap (wl_keyboard) and clipboard (ext-data-control, `OWN_MARK`); `lockState` (Caps/Num Lock from the kernel's LEDs, for `Locks`) |
| gliff/askpass.cpp | ssh's host-key question in the session view: omaremote-gliff is ssh's SSH_ASKPASS (`askpass_main`), the question goes to the session over `<socket>.askpass` (`answer_askpass` in main.cpp, `hostkey` prompt line), other questions to the system askpass; `hostkey_failure` words the failures |
| gliff/clipboard.cpp | Gliff's clipboard: lazy offers, 256 KiB chunks with acks, files into ~/.cache/omaremote/clipboard; shared only while focused |
| common/link.cpp | the socket and shared-memory frame shared by all session processes; `limit_memory` (RLIMIT_DATA `kMaxSessionData`, 4 GiB; a failed `new` exits 147) first in each main |

Build: `ninja -C native/build`.

## Tests, tools, docs

- `python3 -m unittest discover tests`: test_session.py (the supervisor, by section), test_update.py
  (the updater), test_qml_palette.py (source checks: Commons.Color, PlainText, no function hidden by a property or signal), test_paste.py (Input.qml and
  PasteGuard, offscreen through tests/qml/paste.qml; needs the native build), test_limits.py (field
  limits: UI and backend equal, every Input names one, import and sync refuse longer),
  test_store.py (ui/Store.qml against a file on disk, headless in `qs`: a file that does not read, and `StoreEdits`: edits
  queued in order through the backend, shown when the reload is in, one reload for all, a failure said), test_store_ops.py (the backend's
  `store <op>`, `sync` and `import` writing connections.json: two processes at once (also a sync and ops), unknown
  keys, a file that does not read is never written, links, bounds, the settled quirks (`Quirks`), `read resolved`),
  test_quick.py (Format.quickCredential through tests/qml/format.qml), test_import.py (.rdp, Remmina,
  1Remote, ~/.ssh/config: parsers, refused values, idempotent re-import), test_gliff.py (the protocol
  against gliff-proto's fixtures via gliff-proto-test, the ssh command, exit messages; Decoder: omaremote-gliff against a fake
  gliff-server with ffmpeg-made pictures), test_memory.py (rdp-gfx-test, every session process's memory ceiling), test_session_keys.py (the session
  keys through tests/qml/sessionkeys.qml, and every chord and hint following the setting), test_picture.py (where a picture falls on the screen's pixels, tests/qml/picture.qml), test_clipboard.py
  (a session tab's clipboard through tests/qml/clipboard.qml against a fake session socket: wl-paste only,
  nothing when not shared, size and time limits; cursors: size limit, at most 64 kept), test_vnc.py (omaremote-vnc
  against a fake RFB server: a server stalling mid-message ends the session, an idle one is kept), test_ssh.py
  (omaremote-ssh with a stand-in ssh: a dropped connection tried again, what is never retried; the
  see-through background in the shared frame and through RdpView, tests/qml/terminal.qml), test_scrollbar.py (an SSH tab's scrollbar: omaremote-ssh's `scrollbar` lines, RdpView through tests/qml/scrollbar.qml), test_search.py (an SSH tab's find bar: RdpView's `search` lines and counts through tests/qml/search.qml; the search itself is test_ssh.py's Searching), test_scrollhint.py (ui/ScrollHint.qml through tests/qml/scrollhint.qml: hidden at rest, shown while scrolling), test_another.py (a second SSH session: Body.qml offscreen over session records of its own), test_splits.py (js/Splits.js through tests/qml/splits.qml), test_split_window.py (splits in Body.qml offscreen, a backend whose launch writes the record), test_split_keys.py (real key events into SessionView.qml and ActionMenu.qml, singletons stood in for), test_window_reconnect.py (Reconnect in an own window: SessionWindow.qml offscreen from a copy of ui/ whose shell calls it), test_pane_menu.py (RdpView answers `menu` only after its own right click), test_glass.py (Omarchy's
  Glassy/Transparent: the contrast maths on every installed theme, the real window over magenta and green: one
  plane per region, SSH tabs at the terminal's alpha).
- `debugAction` in Body.qml drives the UI offscreen for screenshots (OMAREMOTE_SNAPSHOT and
  OMAREMOTE_ACTIONS, read by ui/boot/shell.qml; `wait:<ms>` between actions lets a session show up).
- docs/plugin-interface.md (the bar plugin's contract), docs/security-review.md (before every
  release), docs/releases/<tag>.md (notes prepended to a release).
