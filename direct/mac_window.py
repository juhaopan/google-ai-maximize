"""The window of aistudio.py on macOS: Chrome's page, read and worked through the system's
accessibility interface (AXUIElement), as UI Automation is used on Windows.

A page snapshot is the same list of nodes in document order, with the control types of UI
Automation, so that the page rules of aistudio.py and of what builds on it hold on both systems.
Where Chrome shows the two interfaces a different tree, this file makes up for it:

- a switch is a check box here and a button there, as is a button that opens a menu;
- a heading, a link and a cell of a table carry their words themselves there, the first two
  without a text node below them;
- a table lists its cells a second time under its columns and its header, which are not read;
- an entry of a list box is a text here, told from plain text by the class or id it carries;
- an entry of a menu that can be ticked is a radio button there, and a menu entry like any other
  here, told apart by carrying a value.

A slider cannot be given a number here, only stepped (see `slide`). There are no text ranges as
UI Automation has them, but text markers, which run the blocks of a page together (see
`text_between`).

Files are given to a page through the system's file dialog, which takes no path. It opens in
the folder the browser last took a file from, so each file is put into a folder of the
account's own first, and chosen there by its name.

The process that calls this needs the system's permission for accessibility: the terminal for
what is run in one, the program the service was started with for the service. While the screen
is locked the system shows this interface no window at all, so nothing here works then.
"""

import ctypes
import json
import os
import shutil
import subprocess
import time
import unicodedata
from contextlib import suppress
from pathlib import Path

from ApplicationServices import (AXIsProcessTrusted, AXIsProcessTrustedWithOptions, AXTextMarkerRangeCopyEndMarker,
                                 AXTextMarkerRangeCopyStartMarker, AXUIElementCopyAttributeValue,
                                 AXUIElementCopyMultipleAttributeValues, AXUIElementCopyParameterizedAttributeValue,
                                 AXUIElementCreateApplication,
                                 AXUIElementIsAttributeSettable, AXUIElementPerformAction,
                                 AXUIElementSetAttributeValue, AXUIElementSetMessagingTimeout, AXValueCreate,
                                 AXValueGetValue, kAXValueCGPointType, kAXValueCGSizeType)

import dedicated_browser as browser
from aistudio import (BUTTON, COMBO, EDIT, LINK, LIST, MENU_ITEM, OPTION, SLIDER, SPINNER, TAB, TEXT, TOOLBAR, Node,
                      prompt_box, wait_for)
from vault import Failure

CHECKBOX, IMAGE, RADIO, STATUS, GROUP, DOCUMENT, WINDOW = 2, 6, 13, 17, 26, 30, 32
# What Chrome calls a node here, as the control type UI Automation gives the same node.
KINDS = {
    "AXButton": BUTTON, "AXPopUpButton": BUTTON, "AXMenuButton": BUTTON, "AXDisclosureTriangle": BUTTON,
    "AXCheckBox": CHECKBOX, "AXComboBox": COMBO, "AXTextArea": EDIT, "AXTextField": EDIT, "AXLink": LINK,
    "AXImage": IMAGE, "AXList": LIST, "AXMenu": 9, "AXMenuBar": 10, "AXMenuItem": MENU_ITEM,
    "AXProgressIndicator": 12, "AXRadioButton": RADIO, "AXScrollBar": 14, "AXSlider": SLIDER,
    "AXIncrementor": SPINNER, "AXTabGroup": 18, "AXStaticText": TEXT, "AXHeading": TEXT, "AXToolbar": TOOLBAR,
    "AXGroup": GROUP, "AXWebArea": DOCUMENT, "AXTable": 36, "AXRow": 29, "AXCell": 29, "AXSplitter": 38,
}
REFINED = {
    ("AXCheckBox", "AXSwitch"): BUTTON, ("AXCheckBox", "AXToggle"): BUTTON, ("AXRadioButton", "AXTabButton"): TAB,
    ("AXGroup", "AXApplicationStatus"): STATUS, ("AXGroup", "AXApplicationDialog"): WINDOW,
    ("AXGroup", "AXApplicationAlertDialog"): WINDOW,
}
ASKED = ("AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXDOMIdentifier", "AXDOMClassList",
         "AXEnabled", "AXURL", "AXChildren")
UNSUPPORTED = -25206  # the element has no such action
OPENING_SECONDS = 15
DIALOG_SECONDS = 8
PRESS_SECONDS = 2  # how long a button that is switched off is waited for
SIZE = (1500, 1000)
# In the file dialog, which another process of the system draws: what it calls its parts.
DIALOG, CONFIRM, CANCEL = "AXSheet", "OKButton", "CancelButton"


class Unanswered(Exception):
    """The browser did not carry out what it was asked, or what was asked for is gone."""


def trusted():
    return bool(AXIsProcessTrusted())


def responsible():
    """The program the system holds responsible for this process: the one to allow. "" if unknown."""
    with suppress(Exception):
        system = ctypes.CDLL(None)
        pid = system.responsibility_get_pid_responsible_for_pid(os.getpid())
        buffer = ctypes.create_string_buffer(4096)
        if pid > 0 and system.proc_pidpath(pid, buffer, len(buffer)) > 0:
            return buffer.value.decode("utf-8", "replace")
    return ""


def locked():
    """Whether the screen is locked. False when the system does not say."""
    with suppress(Exception):
        import Quartz
        session = Quartz.CGSessionCopyCurrentDictionary()
        return bool(session and session.get("CGSSessionScreenIsLocked"))
    return False


def screen_locked():
    return Failure("SCREEN_LOCKED", "")


def require_access(ask=True):
    """Raise unless this process may use the accessibility interface, and the screen is unlocked.

    Asking has the system show its own dialog, once, and list the program in its settings. It is
    the owner who switches it on there.
    """
    if locked():
        raise screen_locked()
    if trusted():
        return
    if ask:
        with suppress(Exception):
            AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True})
    program = responsible()
    raise Failure("ACCESSIBILITY_REQUIRED", "要允许的程序：" + (program or "启动本服务或本命令的那个程序") + "。")


def attribute(element, name):
    error, value = AXUIElementCopyAttributeValue(element, name, None)
    return value if error == 0 else None


def words(value):
    return str(value) if isinstance(value, str) else ""


def items(value):
    """The entries of a list the system gave, [] for what stands in for a missing one."""
    if value is None or isinstance(value, (str, bytes)) or not hasattr(value, "__iter__"):
        return []
    return list(value)


def kind(role, subrole, marked, listed):
    if role == "AXStaticText" and (marked or listed):
        return OPTION  # an entry of a list box; UI Automation calls list items the same
    if role == "AXGroup" and listed and not subrole:
        return OPTION
    return REFINED.get((role, subrole), KINDS.get(role, 25))


def place(window):
    position, size = attribute(window, "AXPosition"), attribute(window, "AXSize")
    if position is None or size is None:
        return None
    _, point = AXValueGetValue(position, kAXValueCGPointType, None)
    _, extent = AXValueGetValue(size, kAXValueCGSizeType, None)
    return round(point.x), round(point.y), round(extent.width), round(extent.height)


def corner():
    """The bottom right corner of the screen that reaches furthest right, and lowest of those.

    A window put there stays on no other screen. The system keeps a strip of it on this one.
    """
    import Quartz
    _, displays, _ = Quartz.CGGetActiveDisplayList(32, None, None)
    edges = [(bounds.origin.x + bounds.size.width, bounds.origin.y + bounds.size.height)
             for bounds in map(Quartz.CGDisplayBounds, displays or [])]
    right, bottom = max(edges, default=(1, 1))
    return right - 1, bottom - 1


def in_front():
    """The pid of the application that has the keyboard, or None."""
    with suppress(Exception):
        from AppKit import NSWorkspace
        application = NSWorkspace.sharedWorkspace().frontmostApplication()
        return int(application.processIdentifier()) if application else None
    return None


def settable(element, name):
    error, yes = AXUIElementIsAttributeSettable(element, name, None)
    return error == 0 and bool(yes)


def same_name(one, other):
    """Whether two file names are one name: the system keeps accented letters in either of two forms."""
    return unicodedata.normalize("NFC", str(one)) == unicodedata.normalize("NFC", str(other))


def below(root, accept, limit=800):
    """The first element under `root`, by its children, that `accept(role, element)` takes."""
    queue = [root]
    for element in queue:
        role = attribute(element, "AXRole")
        if accept(role, element):
            return element
        if len(queue) < limit:
            queue.extend(items(attribute(element, "AXChildren")))
    return None


def part(root, identifier):
    return below(root, lambda _, element: attribute(element, "AXIdentifier") == identifier)


def listed_file(dialog, name):
    """The name of that file as the file dialog lists it, or None while it does not.

    In a list the rows are children like any others. The view in columns keeps what a column
    holds apart from its children, and the folder shown is its last column.
    """
    named = lambda _, element: (found := attribute(element, "AXFilename")) is not None and same_name(found, name)
    found = below(dialog, named)
    if found is not None:
        return found
    columns = below(dialog, lambda role, _: role == "AXBrowser")
    for column in reversed(items(attribute(columns, "AXColumns")) if columns is not None else []):
        for content in items(attribute(column, "AXContents")):
            found = below(content, named, 300)
            if found is not None:
                return found
    return None


def choose_file(entry, ready):
    """Have the file dialog take that entry as chosen. True once `ready()` says so.

    What can be selected differs with the view: a row of a list itself, an entry of a column
    through its list. What the dialog answers to being asked says nothing, so only `ready` counts.
    """
    child = entry
    for _ in range(5):
        parent = attribute(child, "AXParent")
        if parent is None:
            return False
        for key in ("AXSelectedRows", "AXSelectedChildren"):
            if settable(parent, key):
                AXUIElementSetAttributeValue(parent, key, [child])
                if wait_for(ready, .4, every=.02):
                    return True
        if settable(child, "AXSelected"):
            AXUIElementSetAttributeValue(child, "AXSelected", True)
            if wait_for(ready, .4, every=.02):
                return True
        child = parent
    return False


def remember_folder(profile, folder):
    """Have this browser open its next file dialog in that folder. Only while it is closed."""
    file = profile / "Default" / "Preferences"
    with suppress(OSError, ValueError, AttributeError, TypeError):
        settings = json.loads(file.read_text(encoding="utf-8"))
        if settings.get("selectfile", {}).get("last_directory") == str(folder):
            return
        settings.setdefault("selectfile", {})["last_directory"] = str(folder)
        temporary = file.with_name("Preferences.gam")
        temporary.write_text(json.dumps(settings, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(temporary, file)


def selected(element):
    """Whether a radio button, tab, menu or list entry is the chosen one. None when it says nothing."""
    if attribute(element, "AXRole") in ("AXRadioButton", "AXMenuItem"):
        value = attribute(element, "AXValue")
        return bool(value) if isinstance(value, (bool, int, float)) else None
    chosen = attribute(element, "AXSelected")
    return bool(chosen) if isinstance(chosen, (bool, int)) else None


def amount(element):
    """The number a slider or a number box stands at, or None."""
    with suppress(TypeError, ValueError):
        return float(attribute(element, "AXValue"))
    return None


class Pattern:
    """What aimode.py and aistudio_video.py read off an element themselves, under the names UI
    Automation has for it."""

    def __init__(self, read, element):
        self.read, self.element = read, element

    @property
    def CurrentIsSelected(self):
        return bool(self.read(self.element))

    @property
    def CurrentValue(self):
        return self.read(self.element)


class Window:
    def __init__(self, exe, profile):
        require_access()
        self.exe, self.profile = exe, profile
        self.app = self.handle = None
        # Where the files of a request are put for the file dialog to find them.
        self.uploads = Path(profile).parent / "uploads" if profile is not None else None

    def _roots(self):
        owned = browser.owned_processes(self.exe, self.profile)
        pids = {item.ProcessId for item in owned}
        return [item.ProcessId for item in owned if item.ParentProcessId not in pids]

    def launch(self, url, job, *args):
        """An ordinary window, parked where it is out of the way, with the keyboard given back.

        Chrome takes the foreground with every window it opens, and puts the window fully on the
        screen, whatever it is told. Both are undone here as soon as they happen. Started by the
        system rather than by this process, as on Windows.
        """
        import Quartz
        self._clear_uploads()
        with suppress(OSError):
            self.uploads.mkdir(exist_ok=True)
            remember_folder(self.profile, self.uploads)
        before = in_front()
        switches = [f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
                    "--disable-sync", *browser.proxy_args(), "--force-renderer-accessibility",
                    "--hide-crash-restore-bubble",
                    # A window that other windows cover would stop drawing, and with it the tree read here.
                    "--disable-backgrounding-occluded-windows",
                    f"--window-size={SIZE[0]},{SIZE[1]}", *args, url]
        bundle = self.exe.parents[2] if len(self.exe.parents) > 2 else self.exe
        try:
            if bundle.suffix == ".app":
                started = subprocess.run(["/usr/bin/open", "-g", "-n", "-a", str(bundle), "--args", *switches],
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, timeout=30).returncode == 0
            else:
                subprocess.Popen([str(self.exe), *switches], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                started = True
        except (OSError, subprocess.SubprocessError):
            started = False
        if not started:
            raise Failure("BROWSER_UNAVAILABLE", "专用浏览器启动失败。")
        deadline = time.monotonic() + OPENING_SECONDS
        root = None
        while root is None and time.monotonic() < deadline:
            root = next(iter(self._roots()), None)
            if root is None:
                time.sleep(.02)
        if root is None:
            raise Failure("BROWSER_UNAVAILABLE", "专用浏览器启动失败。")
        # At once: nothing else would end it if this process were killed while the window opens.
        with suppress(Exception):
            browser.protect_process(job, root)
        self.app = AXUIElementCreateApplication(root)
        AXUIElementSetMessagingTimeout(self.app, 5.0)
        earlier = AXUIElementCreateApplication(before) if before and before != root else None
        target = AXValueCreate(kAXValueCGPointType, Quartz.CGPoint(*corner()))
        calm = None
        while time.monotonic() < deadline:
            if attribute(self.app, "AXFrontmost"):
                calm = None
                if earlier is not None:
                    AXUIElementSetAttributeValue(earlier, "AXFrontmost", True)
            elif self.handle is not None:
                calm = calm or time.monotonic()
                # It takes the foreground a moment after its window is there, and only once.
                if time.monotonic() - calm > .4:
                    self._widen()
                    return
            if self.handle is None:
                self.handle = next(iter(self._windows()), None)
                if self.handle is not None:
                    AXUIElementSetAttributeValue(self.handle, "AXPosition", target)
            time.sleep(.005)
        if self.handle is None:
            # Locked since this began: the window is there, and the system keeps it to itself.
            raise screen_locked() if locked() else Failure("BROWSER_UNAVAILABLE", "专用浏览器没有打开窗口。")

    def _windows(self):
        """The browser's windows. With the screen locked the system gives the application itself
        in their place, which is none."""
        if self.app is None:
            return []
        return [window for window in items(attribute(self.app, "AXWindows")) if attribute(window, "AXRole") == "AXWindow"]

    def _widen(self):
        """The size asked for, which Chrome cuts down to the screen while the window is on it."""
        with suppress(Exception):
            import Quartz
            now = place(self.handle)
            if now and (now[2] < SIZE[0] or now[3] < SIZE[1]):
                AXUIElementSetAttributeValue(self.handle, "AXSize",
                                             AXValueCreate(kAXValueCGSizeType, Quartz.CGSize(*SIZE)))

    def protect(self, job):
        for pid in self._roots():
            browser.protect_process(job, pid)

    def close(self):
        try:
            browser.quit_browser(self.exe, self.profile)
        finally:
            self._clear_uploads()

    def _clear_uploads(self):
        """Nothing in that folder is the only copy of anything: links and copies made here."""
        with suppress(OSError):
            for file in self.uploads.iterdir():
                with suppress(OSError):
                    file.unlink()

    def _web_area(self):
        """The page of the window's tab: the first web area below the window, before any frame's."""
        windows = [self.handle] if self.handle is not None else []
        for _ in range(2):
            for window in windows:
                queue = [window]
                for element in queue:
                    if len(queue) > 2000:
                        break
                    if attribute(element, "AXRole") == "AXWebArea":
                        return element
                    queue.extend(items(attribute(element, "AXChildren")))
            # The window was replaced: whatever windows the browser has now.
            windows = self._windows()
        return None

    def _pairs(self):
        root = self._web_area()
        if root is None:
            return []
        pairs = []

        def visit(element, depth, listed):
            error, values = AXUIElementCopyMultipleAttributeValues(element, ASKED, 0, None)
            if error != 0 or values is None:
                if depth == 0:
                    raise Unanswered()
                return  # gone while the page was read
            role, subrole, title, description, value, identifier, classes, enabled, address, children = values
            role, subrole = words(role), words(subrole)
            identifier = words(identifier)
            classes = " ".join(str(c) for c in items(classes))
            control = kind(role, subrole, bool(identifier or classes), listed)
            if role == "AXMenuItem" and isinstance(value, (bool, int, float)):
                control = RADIO  # one that can be ticked, as a model in AI Mode's menu
            name = words(title) or words(description)
            if role == "AXStaticText" and isinstance(value, str):
                name = str(value) or name
            if depth == 0:
                identifier = "RootWebArea"
            link = ""
            if (control == LINK or depth == 0) and hasattr(address, "absoluteString"):
                link = str(address.absoluteString() or "")
            at = len(pairs)
            pairs.append((Node(control, name, enabled is not False, identifier, classes, link), element))
            below = items(children)
            if role == "AXTable":
                below = [child for child in below if attribute(child, "AXRole") == "AXRow"]
            if role == "AXHeading" or control == OPTION and role == "AXStaticText":
                return  # their words are their name
            if control == LINK and len(below) == 1 and attribute(below[0], "AXRole") == "AXStaticText":
                return
            for child in below:
                visit(child, depth + 1, role == "AXList")
            if role == "AXCell" and not name:
                within = "".join(node.name for node, _ in pairs[at + 1:] if node.type == TEXT)
                pairs[at] = (pairs[at][0]._replace(name=within), element)
        visit(root, 0, False)
        return pairs

    def nodes(self):
        for _ in range(5):
            try:
                return [node for node, _ in self._pairs()]
            except Unanswered:  # the page changed while it was read
                time.sleep(.2)
        return []

    def element(self, choose):
        """The element behind the node that `choose` picks from the current page."""
        for _ in range(5):
            with suppress(Unanswered):
                pairs = self._pairs()
                node = choose([node for node, _ in pairs])
                return next((element for own, element in pairs if own is node), None)
            time.sleep(.2)
        return None

    def press(self, choose):
        element = self.element(choose)
        if element is None:
            return False
        if attribute(element, "AXEnabled") is False:
            element = wait_for(lambda: self._switched_on(choose), PRESS_SECONDS, every=.05)
            if element is None:
                raise Unanswered("switched off")
        error = AXUIElementPerformAction(element, "AXPress")
        if error == UNSUPPORTED:
            # What can only be selected, as an entry of a list.
            error = AXUIElementSetAttributeValue(element, "AXSelected", True)
            if error != 0:
                return False
        if error != 0:
            raise Unanswered(error)
        return True

    def text_between(self, after, before, without=()):
        """The words of the page from the end of one element to the start of another, a line for
        each block, leaving out what the elements in `without` say. "" where the page gives none.

        The system gives the words as one run with no break between blocks. Where each block ends
        it can say, so both that and what to leave out are measured as lengths from the start.
        """
        web = self._web_area()
        if web is None:
            return ""

        def asked(name, of):
            error, value = AXUIElementCopyParameterizedAttributeValue(web, name, of, None)
            return value if error == 0 else None

        def ends(element):
            span = asked("AXTextMarkerRangeForUIElement", element)
            if span is None:
                return None, None
            return AXTextMarkerRangeCopyStartMarker(span), AXTextMarkerRangeCopyEndMarker(span)

        start, end = ends(after)[1], ends(before)[0]
        if start is None or end is None:
            return ""

        def upto(marker):
            span = asked("AXTextMarkerRangeForUnorderedTextMarkers", [start, marker])
            return words(asked("AXStringForTextMarkerRange", span)) if span is not None else ""

        whole = upto(end)
        breaks, marker, stuck = set(), start, 0
        while whole and stuck < 3:
            marker = asked("AXNextParagraphEndTextMarkerForTextMarker", marker)
            if marker is None:
                break
            length = len(upto(marker))
            if length >= len(whole):
                break
            stuck = stuck + 1 if length in breaks else 0
            breaks.add(length)
        dropped = set()
        for element in without:
            first, last = ends(element)
            if first is not None and (words_of := upto(last)[len(upto(first)):]):
                at = len(upto(first))
                dropped.update(range(at, at + len(words_of)))
        lines, line = [], []
        for at, letter in enumerate(whole):
            if at in breaks:
                lines.append("".join(line))
                line = []
            if at not in dropped:
                line.append(letter)
        lines.append("".join(line))
        return "\n".join(line for line in lines if line.replace("\ufffc", "").strip())

    def _switched_on(self, choose):
        """The element once it can be pressed. A press on one that is switched off is reported
        here as done and does nothing, where UI Automation raises. The pages switch some buttons
        off for a moment, and these reads are quick enough to meet one."""
        element = self.element(choose)
        return element if element is not None and attribute(element, "AXEnabled") is not False else None

    def _pattern(self, element, number, name):
        """The selection (10010) or the range (10003) of an element, None for one that has none.
        Nothing else of UI Automation has a counterpart here."""
        read = {10010: selected, 10003: amount}.get(number)
        return Pattern(read, element) if read and read(element) is not None else None

    def chosen(self, choose):
        """Whether a radio button or list item is the selected one. None when it says nothing."""
        element = self.element(choose)
        return selected(element) if element is not None else None

    def ticked(self, choose):
        """Whether a check box is ticked."""
        element = self.element(choose)
        value = attribute(element, "AXValue") if element is not None else None
        return value == 1 if isinstance(value, (bool, int, float)) else None

    def fill(self, text, box=prompt_box):
        element = self.element(box)
        if element is not None:
            AXUIElementSetAttributeValue(element, "AXValue", text)

    def filled(self, box=prompt_box):
        """All of a text box."""
        return self.value(box) or ""

    def number(self, choose):
        element = self.element(choose)
        return amount(element) if element is not None else None

    def slide(self, value, choose):
        """Walk a slider to that number. Chrome takes no number for one here, only a step up or
        down, and the page decides how far a step goes. A number its steps pass by is not
        reached: the slider is left where it then stands, for the caller to read back."""
        element = self.element(choose)
        now = amount(element) if element is not None else None
        for _ in range(200):
            if now is None or abs(now - value) < 1e-6:
                return
            if AXUIElementPerformAction(element, "AXIncrement" if value > now else "AXDecrement") != 0:
                return
            moved = wait_for(lambda: (after := amount(element)) is not None and after != now and (after,), 1, every=.02)
            if not moved or (moved[0] - value) * (now - value) < 0:
                return
            now = moved[0]

    def value(self, box):
        """What a text box holds, "" for an empty one."""
        element = self.element(box)
        if element is None:
            return None
        return words(attribute(element, "AXValue"))

    def _staged(self, path):
        """The file under its own name in the folder the dialog opens in, or None.

        A link to the same file where the disk allows one, else a copy. Not a symbolic link: the
        dialog would follow it, and the browser open its next dialog where the file really is.
        """
        source = Path(path)
        try:
            self.uploads.mkdir(exist_ok=True)
            target = self.uploads / source.name
            for count in range(2, 100):
                if not target.exists() and not target.is_symlink():
                    break
                target = self.uploads / f"{source.stem} ({count}){source.suffix}"
            try:
                os.link(source, target)
            except OSError:
                shutil.copyfile(source, target)
            return target
        except OSError:
            return None

    def _dialogs(self):
        return [element for element in items(attribute(self.handle, "AXChildren"))
                if attribute(element, "AXRole") == DIALOG]

    def pick_file(self, choose, path):
        """Press what opens the system's file dialog and open `path` in it. False if that fails.

        Through this interface alone, with no key pressed, so the browser need not be in front.
        The dialog may still not take a choice made while its application is in the background:
        then the browser is brought forward for the moment it takes, and the foreground given back.
        """
        staged = self._staged(path)
        if staged is None or not self.press(choose):
            return False
        opened = wait_for(self._dialogs, DIALOG_SECONDS, every=.05)
        if not opened:
            return False
        dialog = opened[0]
        confirm = part(dialog, CONFIRM)
        # The dialog fills itself in after it is there.
        entry = wait_for(lambda: listed_file(dialog, staged.name), DIALOG_SECONDS, every=.3) if confirm is not None else None
        if entry is not None:
            ready = lambda: attribute(confirm, "AXEnabled") is True
            taken = choose_file(entry, ready)
            earlier = None
            if not taken:
                earlier = in_front()
                AXUIElementSetAttributeValue(self.app, "AXFrontmost", True)
                taken = choose_file(entry, ready) or wait_for(ready, 1, every=.02)
            try:
                if taken:
                    AXUIElementPerformAction(confirm, "AXPress")
                    if wait_for(lambda: not self._dialogs(), DIALOG_SECONDS, every=.05):
                        return True
            finally:
                if earlier and attribute(self.app, "AXFrontmost"):
                    AXUIElementSetAttributeValue(AXUIElementCreateApplication(earlier), "AXFrontmost", True)
        cancel = part(dialog, CANCEL)
        if cancel is not None:
            AXUIElementPerformAction(cancel, "AXPress")
        return False
