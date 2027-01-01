"""Offline checks of the macOS window, on a made-up accessibility tree."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

if sys.platform != "darwin":
    raise unittest.SkipTest("the window of macOS")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aistudio as studio
import mac_window
from aistudio import BUTTON, COMBO, EDIT, LINK, LIST, MENU_ITEM, OPTION, SLIDER, SPINNER, TAB, TEXT, TOOLBAR, Node
from mac_window import UNSUPPORTED, Unanswered, Window
from vault import Failure

GONE = -25202
MISSING = object()  # what the system gives for an attribute an element does not have


class Address:
    def __init__(self, text):
        self.text = text

    def absoluteString(self):
        return self.text


class Element:
    def __init__(self, role, name="", cls="", *, sub="", value=MISSING, id="", enabled=True, url=None, described=False,
                 children=(), actions=None, gone=False, **more):
        self.attributes = {"AXRole": role, "AXSubrole": sub or MISSING, "AXDOMIdentifier": id or MISSING,
                           "AXDOMClassList": cls.split() if cls else MISSING, "AXEnabled": enabled,
                           "AXURL": Address(url) if url else MISSING, "AXChildren": list(children),
                           "AXTitle": MISSING if described or role == "AXStaticText" else name,
                           "AXDescription": name if described else MISSING,
                           "AXValue": name if role == "AXStaticText" and value is MISSING else value, **more}
        self.actions = {"AXPress": 0} if actions is None else actions
        self.gone, self.done, self.put = gone, [], []


def read(element, name, _):
    if element.gone:
        return GONE, None
    value = element.attributes.get(name, MISSING)
    return (-25205, None) if value is MISSING else (0, value)


def read_many(element, names, _options, _):
    if element.gone:
        return GONE, None
    return 0, [element.attributes.get(name, MISSING) for name in names]


def act(element, action):
    element.done.append(action)
    return element.actions.get(action, UNSUPPORTED)


def put(element, name, value):
    element.put.append((name, value))
    return element.attributes.get("refuses", {}).get(name, 0)


def window_on(*page, address="https://aistudio.google.com/prompts/new_chat"):
    """A window whose tab shows a page with these elements."""
    web = Element("AXWebArea", "Google AI Studio", url=address, children=page)
    frame = Element("AXWindow", "Google AI Studio", children=[
        Element("AXGroup", children=[Element("AXToolbar", children=[Element("AXTextField", "Address")]),
                                     Element("AXGroup", children=[web])])])
    window = Window.__new__(Window)
    window.exe, window.profile, window.handle = None, None, frame
    window.app = Element("AXApplication", "Chrome", AXWindows=[frame], AXFrontmost=False)
    return window


def faked(test):
    for name, stand_in in (("AXUIElementCopyAttributeValue", read), ("AXUIElementCopyMultipleAttributeValues", read_many),
                           ("AXUIElementPerformAction", act), ("AXUIElementSetAttributeValue", put)):
        patcher = patch.object(mac_window, name, stand_in)
        patcher.start()
        test.addCleanup(patcher.stop)
    patcher = patch.object(mac_window.time, "sleep", lambda _: None)
    patcher.start()
    test.addCleanup(patcher.stop)


class TreeTests(unittest.TestCase):
    def setUp(self):
        faked(self)

    def test_a_page_reads_as_the_nodes_ui_automation_gives(self):
        window = window_on(
            Element("AXGroup", cls="chat-turn-container render model", children=[
                Element("AXGroup", cls="markdown-wrapper v4", children=[
                    Element("AXHeading", "标题", value=2, children=[Element("AXStaticText", "标题")]),
                    Element("AXGroup", children=[
                        Element("AXStaticText", "见 "),
                        Element("AXLink", "a.example", url="https://a.example/1", children=[Element("AXStaticText", "a.example")]),
                        Element("AXLink", "两段", url="https://b.example/", children=[
                            Element("AXStaticText", "两"), Element("AXStaticText", "段")])])]),
                Element("AXToolbar", "Response actions", "turn-action-strip pinned")]),
            Element("AXGroup", cls="prompt-box-container", children=[
                Element("AXTextArea", "Enter a prompt", "cdk-textarea-autosize textarea", described=True, value=""),
                Element("AXPopUpButton", "No API key selected", "paid-api-key-button"),
                Element("AXButton", "Run", "ctrl-enter-submits", enabled=False)]),
            Element("AXCheckBox", "Grounding with Google Search", "mdc-switch mdc-switch--selected", sub="AXSwitch", value=1),
            Element("AXCheckBox", "I agree", value=0),
            Element("AXComboBox", "Thinking Level", "mat-mdc-select", value="High", id="mat-select-0"),
            Element("AXList", "Thinking Level", children=[
                Element("AXStaticText", "Low", "mat-mdc-option", children=[Element("AXStaticText", "Low")]),
                Element("AXStaticText", "High", "mat-mdc-option mdc-list-item--selected")]),
            Element("AXList", "Prompts to try", sub="AXContentList", children=[
                Element("AXGroup", cls="ng-star-inserted", children=[Element("AXButton", "Review my code", "starter")])]),
            Element("AXRadioButton", "Code Editor", sub="AXTabButton", value=1),
            Element("AXRadioButton", "Fast", value=0),
            Element("AXMenuItem", "Raw Mode"),
            Element("AXSlider", "Temperature", value=1.0),
            Element("AXIncrementor", "Temperature", value="1"),
            Element("AXGroup", "Saved", sub="AXApplicationStatus"),
            Element("AXGroup", cls="mat-mdc-dialog-container", sub="AXApplicationDialog"),
            Element("AXImage", "A lake", described=True),
            Element("AXSomethingNew", "odd"))
        self.assertEqual(window.nodes(), [
            Node(30, "Google AI Studio", id="RootWebArea", value="https://aistudio.google.com/prompts/new_chat"),
            Node(26, "", cls="chat-turn-container render model"),
            Node(26, "", cls="markdown-wrapper v4"),
            Node(TEXT, "标题"),
            Node(26, ""),
            Node(TEXT, "见 "),
            Node(LINK, "a.example", value="https://a.example/1"),
            Node(LINK, "两段", value="https://b.example/"), Node(TEXT, "两"), Node(TEXT, "段"),
            Node(TOOLBAR, "Response actions", cls="turn-action-strip pinned"),
            Node(26, "", cls="prompt-box-container"),
            Node(EDIT, "Enter a prompt", cls="cdk-textarea-autosize textarea"),
            Node(BUTTON, "No API key selected", cls="paid-api-key-button"),
            Node(BUTTON, "Run", False, cls="ctrl-enter-submits"),
            Node(BUTTON, "Grounding with Google Search", cls="mdc-switch mdc-switch--selected"),
            Node(2, "I agree"),
            Node(COMBO, "Thinking Level", id="mat-select-0", cls="mat-mdc-select"),
            Node(LIST, "Thinking Level"),
            Node(OPTION, "Low", cls="mat-mdc-option"),
            Node(OPTION, "High", cls="mat-mdc-option mdc-list-item--selected"),
            Node(LIST, "Prompts to try"),
            Node(OPTION, "", cls="ng-star-inserted"), Node(BUTTON, "Review my code", cls="starter"),
            Node(TAB, "Code Editor"),
            Node(13, "Fast"),
            Node(MENU_ITEM, "Raw Mode"),
            Node(SLIDER, "Temperature"),
            Node(SPINNER, "Temperature"),
            Node(17, "Saved"),
            Node(32, "", cls="mat-mdc-dialog-container"),
            Node(6, "A lake"),
            Node(25, "odd")])

    def test_the_page_rules_hold_on_what_is_read(self):
        window = window_on(
            Element("AXGroup", cls="prompt-box-container", children=[
                Element("AXTextArea", "Enter a prompt", "cdk-textarea-autosize", value="hi"),
                Element("AXPopUpButton", "No API key selected", "paid-api-key-button"),
                Element("AXButton", "Run", "ctrl-enter-submits")]),
            Element("AXButton", "Gemini Hydrogen gemini-4-hydrogen fast", "model-selector-card"),
            Element("AXHeading", "Save your conversations in Google Drive", "mat-mdc-dialog-title", children=[
                Element("AXStaticText", "Save your conversations in Google Drive")]),
            Element("AXButton", "Decline", "ms-button-borderless"))
        nodes = window.nodes()
        self.assertTrue(studio.prompt_box(nodes) and studio.run_button(nodes).enabled)
        self.assertTrue(studio.shows(nodes, "gemini-4-hydrogen") and studio.unpaid(nodes))
        self.assertEqual(studio.dialog(nodes).name, "Save your conversations in Google Drive")
        self.assertEqual(studio.declines_drive(nodes).name, "Decline")
        self.assertIsNone(studio.blocked(nodes))

    def test_a_frame_is_not_taken_for_the_page(self):
        inner = Element("AXWebArea", "ad", url="https://frame.example/")
        window = window_on(Element("AXGroup", children=[inner]), Element("AXStaticText", "after"))
        nodes = window.nodes()
        self.assertEqual((nodes[0].id, nodes[0].value), ("RootWebArea", "https://aistudio.google.com/prompts/new_chat"))
        self.assertEqual(nodes[2], Node(30, "ad"))

    def test_what_goes_while_the_page_is_read(self):
        window = window_on(Element("AXStaticText", "stays"), Element("AXButton", "leaves", gone=True),
                           Element("AXStaticText", "also stays"))
        self.assertEqual([n.name for n in window.nodes()][1:], ["stays", "also stays"])
        # The page itself went: read again, and say nothing rather than half of it.
        web = window.handle.attributes["AXChildren"][0].attributes["AXChildren"][1].attributes["AXChildren"][0]
        with patch.object(mac_window, "AXUIElementCopyMultipleAttributeValues",
                          lambda element, *rest: (GONE, None) if element is web else read_many(element, *rest)):
            self.assertEqual(window.nodes(), [])
            self.assertIsNone(window.element(lambda nodes: nodes[0]))

    def test_without_a_page_there_are_no_nodes(self):
        window = window_on()
        window.handle.attributes["AXChildren"] = []
        self.assertEqual(window.nodes(), [])
        # A locked screen: the application stands where its windows were.
        window.app.attributes["AXWindows"] = [window.app]
        self.assertEqual(window._windows(), [])


class ActionTests(unittest.TestCase):
    def setUp(self):
        faked(self)

    def test_press(self):
        run = Element("AXButton", "Run", "ctrl-enter-submits")
        option = Element("AXStaticText", "Low", "mat-mdc-option", actions={})
        still = Element("AXStaticText", "plain", actions={}, refuses={"AXSelected": -25205})
        busy = Element("AXButton", "Busy", actions={"AXPress": -25204})
        window = window_on(run, Element("AXList", children=[option]), still, busy)
        self.assertTrue(window.press(studio.run_button))
        self.assertEqual(run.done, ["AXPress"])
        self.assertTrue(window.press(lambda nodes: studio.find(nodes, OPTION, "Low")))
        self.assertEqual(option.put, [("AXSelected", True)])
        self.assertFalse(window.press(lambda nodes: studio.find(nodes, TEXT, "plain")))
        self.assertFalse(window.press(lambda nodes: None))
        # Asked, and nobody knows whether it happened.
        with self.assertRaises(Unanswered):
            window.press(lambda nodes: studio.find(nodes, BUTTON, "Busy"))
        self.assertFalse(studio.attempt(window, lambda nodes: studio.find(nodes, BUTTON, "Busy")))

    def test_a_button_that_is_off_is_waited_for_and_not_pressed_while_off(self):
        button = Element("AXButton", "Models", enabled=False)
        window = window_on(button)
        models = lambda nodes: next((n for n in nodes if n.name == "Models"), None)
        with patch.object(mac_window, "wait_for", lambda check, *_, **__: check()):
            with self.assertRaises(Unanswered):
                window.press(models)
        self.assertEqual(button.done, [])

        def switched_on(check, *_, **__):
            button.attributes["AXEnabled"] = True
            return check()

        with patch.object(mac_window, "wait_for", switched_on):
            self.assertTrue(window.press(models))
        self.assertEqual(button.done, ["AXPress"])

    def test_a_cell_of_a_table_is_named_by_its_words(self):
        cell = Element("AXCell", children=[Element("AXGroup", children=[Element("AXStaticText", "threading")]),
                                           Element("AXStaticText", " and more")])
        window = window_on(Element("AXTable", children=[
            Element("AXRow", children=[cell, Element("AXCell")]),
            Element("AXColumn", children=[cell]), Element("AXGroup", children=[cell])]))
        self.assertEqual([node.name for node in window.nodes() if node.type == 29], ["", "threading and more", ""])

    def test_the_words_between_two_elements_come_a_line_for_each_block(self):
        # The page's words as one run, as the system gives them; markers are places in it.
        page = "Title" "First line." "chip+1" "Second line." "\ufffc" "Footer"
        block_ends = [page.index(part) + len(part) for part in ("Title", "chip+1", "Second line.", "\ufffc", "Footer")]
        block_ends.insert(1, page.index("chip+1"))  # the chip stands in a block of its own
        spans = {}

        def element(name, words_of):
            made = Element("AXGroup", name)
            at = page.index(words_of)
            spans[made] = (at, at + len(words_of))
            return made

        head, chip, bar = element("head", "Title"), element("chip", "chip+1"), element("bar", "Footer")
        window = window_on(head, chip, bar)

        def parameterized(_, name, of, __):
            if name == "AXTextMarkerRangeForUIElement":
                return (0, spans[of]) if of in spans else (-25212, None)
            if name == "AXTextMarkerRangeForUnorderedTextMarkers":
                return 0, tuple(sorted(of))
            if name == "AXStringForTextMarkerRange":
                return 0, page[of[0]:of[1]]
            after = [end for end in block_ends if end > of]
            return (0, after[0]) if after else (-25212, None)

        with patch.object(mac_window, "AXUIElementCopyParameterizedAttributeValue", parameterized), \
                patch.object(mac_window, "AXTextMarkerRangeCopyStartMarker", lambda span: span[0]), \
                patch.object(mac_window, "AXTextMarkerRangeCopyEndMarker", lambda span: span[1]):
            self.assertEqual(window.text_between(head, bar, [chip]), "First line.\nSecond line.")
            self.assertEqual(window.text_between(head, bar), "First line.\nchip+1\nSecond line.")
            self.assertEqual(window.text_between(Element("AXGroup", "unknown"), bar), "")

    def test_text_boxes(self):
        box = Element("AXTextArea", "Enter a prompt", "cdk-textarea-autosize", value="")
        window = window_on(box)
        self.assertEqual((window.value(studio.prompt_box), window.filled()), ("", ""))
        window.fill("第一行\nsecond")
        self.assertEqual(box.put, [("AXValue", "第一行\nsecond")])
        box.attributes["AXValue"] = "第一行\nsecond"
        self.assertEqual(window.filled(), "第一行\nsecond")
        self.assertIsNone(window.value(lambda nodes: None))
        self.assertEqual(window.filled(lambda nodes: None), "")
        window.fill("nothing to fill", lambda nodes: None)

    def test_a_slider_is_walked_to_its_number(self):
        slider, box = Element("AXSlider", "Temperature", value=1.0), Element("AXIncrementor", "Temperature", value="0.35")
        window = window_on(slider, box, Element("AXButton", "none"))
        self.assertEqual((window.number(studio.temperature_slider), window.number(studio.temperature_box)), (1.0, .35))
        self.assertIsNone(window.number(lambda nodes: studio.find(nodes, BUTTON, "none")))

        def stepping(step):
            def step_it(element, action):
                element.done.append(action)
                now = element.attributes["AXValue"] + (step if action == "AXIncrement" else -step)
                element.attributes["AXValue"] = round(min(2.0, max(0.0, now)), 6)
                return 0
            return patch.object(mac_window, "AXUIElementPerformAction", step_it)
        # The temperature of AI Studio moves by whole numbers.
        with stepping(1.0):
            for target, steps, lands in ((2, ["AXIncrement"], 2.0), (0, ["AXDecrement"] * 2, 0.0), (0, [], 0.0),
                                         (1, ["AXIncrement"], 1.0), (.35, ["AXDecrement"], 0.0)):
                slider.done.clear()
                window.slide(target, studio.temperature_slider)
                self.assertEqual((slider.done, window.number(studio.temperature_slider)), (steps, lands))
        slider.attributes["AXValue"] = 1.0
        with stepping(.05):
            window.slide(.35, studio.temperature_slider)
            self.assertAlmostEqual(window.number(studio.temperature_slider), .35)
        # One that does not move is asked once.
        slider.done.clear()
        with patch.object(mac_window, "wait_for", lambda check, *_, **__: check()):
            window.slide(2, studio.temperature_slider)
        self.assertEqual(slider.done, ["AXIncrement"])
        window.slide(1, lambda nodes: None)

    def test_what_is_ticked_and_what_is_chosen(self):
        window = window_on(Element("AXCheckBox", "on", value=1), Element("AXCheckBox", "off", value=0),
                           Element("AXRadioButton", "Fast", value=1, AXSelected=False),
                           Element("AXRadioButton", "Thinking", value=0),
                           Element("AXList", children=[Element("AXStaticText", "Low", "mat-mdc-option", AXSelected=True)]),
                           Element("AXStaticText", "says nothing"))
        named = lambda name: lambda nodes: next((n for n in nodes if n.name == name), None)
        self.assertEqual((window.ticked(named("on")), window.ticked(named("off")), window.ticked(named("absent"))),
                         (True, False, None))
        self.assertEqual([window.chosen(named(name)) for name in ("Fast", "Thinking", "Low", "says nothing", "absent")],
                         [True, False, True, None, None])

    def test_a_menu_entry_that_can_be_ticked_is_a_radio_button(self):
        window = window_on(Element("AXMenu", children=[Element("AXMenuItem", "Hydrogen", value=1),
                                                       Element("AXMenuItem", "Canvas", value=0),
                                                       Element("AXMenuItem", "Add a file")]))
        self.assertEqual([(node.name, node.type) for node in window.nodes() if node.type in (mac_window.RADIO, MENU_ITEM)],
                         [("Hydrogen", mac_window.RADIO), ("Canvas", mac_window.RADIO), ("Add a file", MENU_ITEM)])
        named = lambda name: lambda nodes: next((n for n in nodes if n.name == name), None)
        self.assertEqual([window.chosen(named(name)) for name in ("Hydrogen", "Canvas", "Add a file")], [True, False, None])

    def test_patterns_under_the_names_of_ui_automation(self):
        fast, slider = Element("AXRadioButton", "Fast", value=1), Element("AXSlider", "Duration", value=8.0)
        text = Element("AXStaticText", "plain")
        window = window_on(fast, slider, text)
        # As aimode.py reads the model menu, and aistudio_video.py the length of a video.
        found = {node.name: window._pattern(element, 10010, "IUIAutomationSelectionItemPattern")
                 for node, element in window._pairs() if node.type == 13}
        self.assertEqual({name: pattern.CurrentIsSelected for name, pattern in found.items()}, {"Fast": True})
        self.assertEqual(window._pattern(slider, 10003, "IUIAutomationRangeValuePattern").CurrentValue, 8.0)
        self.assertIsNone(window._pattern(text, 10010, "IUIAutomationSelectionItemPattern"))
        self.assertIsNone(window._pattern(text, 10003, "IUIAutomationRangeValuePattern"))
        self.assertIsNone(window._pattern(text, 10014, "IUIAutomationTextPattern"))


class LaunchTests(unittest.TestCase):
    def setUp(self):
        faked(self)
        self.frame = Element("AXWindow", "Google AI Studio")
        self.chrome = Element("AXApplication", "Chrome")
        self.earlier = Element("AXApplication", "Terminal")
        self.asked = 0
        self.commands, self.remembered = [], []
        self.job = SimpleNamespace(added=[], add=lambda pid: self.job.added.append(pid))
        for target, name, stand_in in (
                (mac_window, "AXUIElementCreateApplication", {4242: self.chrome, 77: self.earlier}.get),
                (mac_window, "AXUIElementSetMessagingTimeout", lambda *_: 0),
                (mac_window, "in_front", lambda: 77), (mac_window, "corner", lambda: (1511, 981)),
                (Window, "_roots", lambda _: [4242]), (mac_window.browser, "proxy_args", lambda: []),
                (mac_window, "remember_folder", lambda profile, folder: self.remembered.append((profile, folder))),
                (mac_window.browser, "protect_process", lambda job, pid: job.add(pid)),
                (mac_window.subprocess, "run", lambda command, **_: self.commands.append(command) or SimpleNamespace(returncode=0))):
            patcher = patch.object(target, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def window(self):
        window = Window.__new__(Window)
        window.exe = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        window.profile, window.app, window.handle = Path("/data/profile"), None, None
        window.uploads = Path(self.enterContext(tempfile.TemporaryDirectory())) / "uploads"
        return window

    def scripted(self, windows, front):
        """Chrome as it answers the nth time it is asked whether it is in front."""
        def answer(element, name, _):
            if element is self.chrome and name == "AXFrontmost":
                self.asked += 1
                return 0, front(self.asked)
            if element is self.chrome and name == "AXWindows":
                return 0, windows(self.asked)
            return read(element, name, _)
        return patch.object(mac_window, "AXUIElementCopyAttributeValue", answer)

    def test_the_foreground_is_given_back_and_the_window_parked(self):
        window = self.window()
        # The window is there from the third look on, and Chrome in front from then to the sixth.
        with self.scripted(lambda n: [self.frame] if n >= 3 else [], lambda n: 3 <= n <= 6):
            window.launch("https://aistudio.google.com/prompts/new_chat", self.job, "--mute-audio")
        command = self.commands[0]
        self.assertEqual(command[:6], ["/usr/bin/open", "-g", "-n", "-a", "/Applications/Google Chrome.app", "--args"])
        self.assertIn("--user-data-dir=/data/profile", command)
        self.assertIn("--force-renderer-accessibility", command)
        self.assertEqual(command[-2:], ["--mute-audio", "https://aistudio.google.com/prompts/new_chat"])
        self.assertEqual(self.job.added, [4242])
        self.assertIs(window.handle, self.frame)
        # The file dialog will open in the account's own folder, which starts out empty.
        self.assertEqual(self.remembered, [(Path("/data/profile"), window.uploads)])
        self.assertEqual(list(window.uploads.iterdir()), [])
        self.assertEqual([name for name, _ in self.frame.put][:1], ["AXPosition"])
        self.assertEqual(self.earlier.put, [("AXFrontmost", True)] * 4)
        self.assertEqual(self.chrome.put, [])

    def test_a_browser_that_was_in_front_itself_is_not_called_back(self):
        window = self.window()
        with patch.object(mac_window, "in_front", lambda: 4242), self.scripted(lambda n: [self.frame], lambda n: n <= 2):
            window.launch("https://example.com/", self.job)
        self.assertEqual(self.chrome.put + self.earlier.put, [])

    def test_no_window(self):
        for is_locked, code in ((False, "BROWSER_UNAVAILABLE"), (True, "SCREEN_LOCKED")):
            window = self.window()
            # A locked screen has the application stand where its windows would be.
            with patch.object(mac_window, "OPENING_SECONDS", .05), patch.object(mac_window, "locked", lambda: is_locked), \
                    self.scripted(lambda n: [self.chrome] if is_locked else [], lambda n: False):
                with self.assertRaises(Failure) as raised:
                    window.launch("https://example.com/", self.job)
            self.assertEqual(raised.exception.error["code"], code)

    def test_a_browser_that_does_not_start(self):
        window = self.window()
        with patch.object(mac_window.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=1)):
            with self.assertRaises(Failure) as raised:
                window.launch("https://example.com/", self.job)
        self.assertEqual(raised.exception.error["code"], "BROWSER_UNAVAILABLE")
        with patch.object(mac_window, "OPENING_SECONDS", .05), patch.object(Window, "_roots", lambda _: []):
            with self.assertRaises(Failure) as raised:
                window.launch("https://example.com/", self.job)
        self.assertEqual((raised.exception.error["code"], self.job.added), ("BROWSER_UNAVAILABLE", []))


class SystemTests(unittest.TestCase):
    def test_access_is_asked_for_once_and_the_program_named(self):
        asked = []
        with patch.object(mac_window, "locked", lambda: False), patch.object(mac_window, "trusted", lambda: False), \
                patch.object(mac_window, "AXIsProcessTrustedWithOptions", asked.append), \
                patch.object(mac_window, "responsible", lambda: "/opt/tools/bin/node"):
            with self.assertRaises(Failure) as raised:
                Window(None, None)
            self.assertEqual(raised.exception.error["code"], "ACCESSIBILITY_REQUIRED")
            self.assertIn("/opt/tools/bin/node", raised.exception.error["message"])
            self.assertEqual(asked, [{"AXTrustedCheckOptionPrompt": True}])
            with self.assertRaises(Failure):
                mac_window.require_access(ask=False)
            self.assertEqual(len(asked), 1)
        with patch.object(mac_window, "locked", lambda: False), patch.object(mac_window, "trusted", lambda: True):
            Window(None, None)

    def test_a_locked_screen_is_said_before_anything_is_opened(self):
        with patch.object(mac_window, "locked", lambda: True), patch.object(mac_window, "trusted", lambda: True):
            with self.assertRaises(Failure) as raised:
                Window(None, None)
        self.assertEqual((raised.exception.error["code"], raised.exception.error["remoteState"]), ("SCREEN_LOCKED", "notStarted"))

    def test_the_corner_is_on_the_screen_furthest_right(self):
        import Quartz
        bounds = lambda x, y, w, h: SimpleNamespace(origin=SimpleNamespace(x=x, y=y), size=SimpleNamespace(width=w, height=h))
        for screens, expected in (
                ({1: bounds(0, 0, 1512, 982)}, (1511, 981)),
                ({1: bounds(0, 0, 1512, 982), 2: bounds(-208, -1080, 1920, 1080)}, (1711, -1)),
                ({1: bounds(0, 0, 1512, 982), 2: bounds(1512, -200, 2560, 1440)}, (4071, 1239)),
                ({1: bounds(0, 0, 1512, 982), 2: bounds(0, 982, 1512, 982)}, (1511, 1963)),
                ({}, (0, 0))):
            with patch.object(Quartz, "CGGetActiveDisplayList", lambda *_: (0, tuple(screens), len(screens))), \
                    patch.object(Quartz, "CGDisplayBounds", screens.get):
                self.assertEqual(mac_window.corner(), expected)


if __name__ == "__main__":
    unittest.main()
