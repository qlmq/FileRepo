# FileRepo

[日本語](docs/README.ja.md)

Keeps an index of the files in your folders and shows them in several kinds of windows.
For Windows.

- **Mix** lists all files below a set of folders in a single list.
- **Dock** is a file manager that shows folders side by side in splits and tabs.
- **Grid** shows the images and videos below a set of folders as thumbnails.

One resident process holds the index in memory and follows changes on disk, so every window
opens at once and stays up to date. It lives in the notification area.

![A Grid window with thumbnails of images and videos](docs/images/grid.png)

| Mix | Dock |
|---|---|
| ![A Mix window with the files of several folders in one list](docs/images/mix.png) | ![A Dock window with three panes](docs/images/dock.png) |

## Installation

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync
```

This creates four programs in `.venv\Scripts`. Run `make-shortcuts.bat` to create the shortcut
"FileRepo" to `filerepo-tray` in the project folder, and move or copy it wherever you like.

The very first start opens a Dock window. To open other windows, right click on the icon in the
notification area.

After updating FileRepo, select **Quit** in the tray menu and run `uv sync` again. Programs cannot be
replaced while they are running.

| Program | What it does |
|---|---|
| `filerepo-mix [name]` | Opens a new Mix window, or the one with this name |
| `filerepo-dock [name]` | Opens a new Dock window, or the one with this name |
| `filerepo-grid [name]` | Opens a new Grid window, or the one with this name |
| `filerepo-tray` | Starts the resident process and shows the windows that were open when it ended, or a Dock window the very first time. If it is running already, shows the window used last |

They also work with `uv run`, but closing the terminal may then end the resident process.

[FFmpeg](https://ffmpeg.org/) is optional. Grid windows need it for thumbnails of videos and of some
image formats such as AVIF. If it is not in `PATH`, choose it in **Settings > Thumbnails**.

## Windows and their settings

Every window is like an app of its own: it has a name, and remembers its position, folders,
columns and other settings separately.

- With a name, that window is opened, and created if it does not exist. For example,
  `make-shortcuts.bat mix Videos` creates a shortcut to the Mix window named "Videos".
- Without a name, a new window is opened. `make-shortcuts.bat mix` creates a shortcut that does this.
- A closed window stays in the menu of the tray icon with its settings. If you prefer, closing a
  window can delete it instead: see **Settings > General**.
- The **Window** menu renames a window, or closes it and deletes its settings.

To choose the folders of a Mix or Grid window, add them in **Settings > Contents** or drop them on the list there.
Drag them within the list to change their order in the tree.

**Settings > Icon** gives a window an icon of its own, made from an image file. The image is copied, so the
file is not needed afterwards. To give its shortcut the same icon, create the shortcut again, e.g. with
`make-shortcuts.bat mix Videos`.

By default, several files can be selected at once. Turn off **Window > Select Multiple Files** to
select only one at a time in this window.

**Settings** (the gear in the title bar) shows the settings of the window and those of the whole app: language, accent
color, starting with Windows, and the state of the index. Changes take effect at once, except
for the language, which changes the next time FileRepo starts. Light or dark follows Windows.

The colors are made from the accent color. To change single ones, use **Settings > Colors**.

**Settings > Fonts** has the font, size and style of every part, such as lists, tabs and menus. There is
one such page for the whole app, and one for the window from which the settings were opened. What is
left at the default in a window follows the whole app.

Closing all windows does not end the resident process. Use **Quit** in the tray menu. **Restart FileRepo**,
also there, starts it again with the windows that are open, e.g. after you have changed the language.

## Folders and the index

The folders chosen in the settings of Mix and Grid windows and those shown by Dock panes with *Files in All Subfolders*
are added to the index. They stay there when a window no longer needs them, until you select
**Clean Up Unused Folders** in **Settings > Index**. Folders used by a closed window are kept.

- Changes show up by themselves. Network drives do not always report changes, so they are
  also rescanned every 10 minutes. Following them can be turned off in **Settings > Index**.
  They are then only read when FileRepo starts and when you rescan or reload.
- If a folder is unavailable, e.g. because its drive is disconnected, its last known files
  are still shown. It is tried again every minute.
- Hidden and system files are not indexed.
- The resident process may keep you from safely removing an external drive with indexed
  folders. Quit it first.

## Thumbnails

Thumbnails are made when they come into view, and stored so that they show up at once the next time.
Moving a file does not make a new one necessary. **Settings > Thumbnails** has their size and the
space that they may take. **Clean Up Unused Folders** also drops those of files that are gone.

Grid windows show all images and videos, unless you choose extensions in their settings.

## Keys and mouse

| In all windows | |
|---|---|
| Show the filter, hide it | `Ctrl+F`, `Esc` |
| Rescan or reload | `F5` |
| Settings | `Ctrl+,` |
| Close the window and delete its settings | `Ctrl+Shift+Q` |
| Show in Explorer | `Ctrl+E` or middle click on a file |
| Select several files | `Ctrl` and click to toggle one, `Shift` and click for a range. Or drag from a blank area or beside the name, with `Ctrl` to toggle or `Shift` to add |
| Copy files, to paste them in Dock windows or other apps | `Ctrl+C` |
| Copy names | `Ctrl+Shift+C` |
| Copy parts of names | The submenu of **Copy Name** in the context menu of the files, see [Custom Copy](#custom-copy) |
| Choose columns | Right click on the column headers |
| Copy full paths | The context menu of the files, of a folder in the tree, or of a tab in Dock windows |

| In Mix and Grid windows | |
|---|---|
| Open a folder of the tree in Explorer | Middle click |
| Drag files to Dock windows or other apps | Mix: drag the icon, the name or any selected file. Grid: drag a selected file. If nothing happens, turn on **Window > Allow Dragging Files** |
| Show the files of all folders again | Click **All** or the blank space in the tree |

| In Mix windows | |
|---|---|
| Show only the files directly in the selected folder | Turn off the button at the right end of the status bar |

| In Grid windows | |
|---|---|
| Select several files | Drag from anywhere except a selected file. With `Ctrl` or `Shift`, from there, too |
| Choose a folder | `Ctrl+L` or the button at the bottom left |
| Larger or smaller thumbnails | `Ctrl` and the mouse wheel, `Ctrl++`, `Ctrl+-` |
| Try again to make missing thumbnails | `F5` |

| In Dock windows | |
|---|---|
| New tab, close | `Ctrl+T`, `Ctrl+W` |
| New tab at the end | Double click on the blank space next to the tabs |
| Split right, down | `Ctrl+Shift+Right`, `Ctrl+Shift+Down` |
| Back, forward, up | `Alt+Left`, `Alt+Right`, `Alt+Up` |
| Edit the address | `Ctrl+L` |
| Show or hide the address bar | `Ctrl+Shift+L` |
| Open a folder in a new tab | Middle click, or the context menu. With several folders selected, `Enter`, too |
| Cut, paste | `Ctrl+X`, `Ctrl+V` |
| Rename | `F2` |
| Move to the recycle bin, delete permanently | `Del`, `Shift+Del` |
| Show hidden files | `Ctrl+H` |
| Drag and drop | Drag the icon, the name or any part of a selected row. Moves, also between drives. Hold `Ctrl` to copy. Files dropped on a program, batch file or shortcut are opened with it. |

The **View** button in the status bar of a pane selects whether it shows files and folders, only files, or the
files in all subfolders, and whether it has an address bar. The same menu is in the **Pane**
menu, for the highlighted pane. A hidden address bar still appears while you edit the address with `Ctrl+L`.

**Apply Column Widths to Other Panes** in the **Pane** menu or in the context menu of the column
headers gives all panes of the window the column widths of this pane.

**Lock** in the context menu of a tab or in the **Pane** menu keeps a pane from being closed.

## Custom Copy

**Copy Name** in the context menu of the files has a submenu with the parts of their names that match your regular
expressions. Click one to copy it. With `-([0-9.]+)`, it offers `1.0` for a file named `example-1.0.exe`.
Add the expressions in **Settings > Custom Copy**. Every window has its own.

- If an expression has groups in `( )`, only what these match is copied. Several groups or matches are offered one by one.
- The extension is left out, unless you turn on **Extension**.
- With several files selected, the part is copied from each of them, one per line.
- The syntax is that of [Python](https://docs.python.org/3/library/re.html#regular-expression-syntax).
  Upper and lower case differ, unless the expression begins with `(?i)`.

## Where data is stored

Settings, the index, the thumbnails and the error log (`errors.log`) are stored in `data` in the project
folder, and nothing is written elsewhere. Only **Start with Windows** adds a value to the
registry (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`). The log can contain paths of
your files, so check it before sharing it.

## Translations

To add a language, copy
`src/filerepo/gui/translations/ja.json`, name it after the language code, and translate the
values. `uv run pytest` reports missing and unused texts.

## License

[MIT](LICENSE)

These packages are installed as dependencies and are not part of this repository:

| Package | License |
|---|---|
| PySide6, shiboken6 (Qt for Python) | LGPL-3.0 |
| PySide6-QtAds (Qt Advanced Docking System) | LGPL-2.1 |
| pywin32 | PSF |

`uv sync` also installs [pytest](https://docs.pytest.org/) (MIT) and what it needs, which only the tests use.
