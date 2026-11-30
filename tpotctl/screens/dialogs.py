"""Small modal dialogs shared by the screens."""

from typing import List, Optional

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Checkbox, Input, Label, OptionList, Static

from tpotctl import glyphs, theme
from tpotctl.widgets.nav import DialogTitle, NavInput, NavModal, NavOptionList, NavScroll


def finding_lines(lines: List[str]) -> Text:
    text = Text()
    for line in lines:
        if line.startswith("ERROR"):
            text.append(f"{glyphs.g('fail')} {line}\n", style=f"bold {theme.color('error')}")
        elif line.startswith("WARNING"):
            text.append(f"{glyphs.g('warn')} {line}\n", style=theme.color("warn"))
        else:
            text.append(line + "\n")
    return text


class ConfirmDialog(NavModal):
    """Yes / no, dismissed with True or False."""

    BINDINGS = [Binding("escape", "no", "Back"), Binding("y", "yes", "Yes", show=False)]

    def __init__(self, title: str, body=None, yes: str = "Yes", no: str = "Back", allow_yes: bool = True):
        super().__init__()
        self.title_text, self.body, self.yes_label, self.no_label = title, body, yes, no
        self.allow_yes = allow_yes

    # the key of the yes in the hint below the frame (QuitDialog: q)
    YES_KEY = "y"

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog compact" + (" no-body" if self.body is None else "")) as dialog:
            yield DialogTitle(self.title_text)
            if self.body is not None:
                with NavScroll():
                    yield Static(self.body)
            with Horizontal(classes="actions"):
                if self.allow_yes:
                    yield Button(self.yes_label, variant="primary", id="yes")
                yield Button(self.no_label, id="no")
        keys = ([f"{self.YES_KEY} {self.yes_label.lower()}"] if self.allow_yes else []) + [f"esc {self.no_label.lower()}"]
        dialog.border_subtitle = "  ".join(keys)

    def on_mount(self) -> None:
        # the safe answer has the focus: enter only closes the question
        self.query_one("#no", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_yes(self) -> None:
        if self.allow_yes:
            self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class QuitDialog(ConfirmDialog):
    """Quit the T-Pot Manager?: q again (or ctrl+q, see TpotApp.action_quit) is the yes."""

    BINDINGS = [Binding("q", "yes", "Quit", show=False)]
    YES_KEY = "q"


class NoticeDialog(NavModal):
    """A text to read and one Back; esc or Back closes it."""

    BINDINGS = [Binding("escape", "close", "Back")]

    def __init__(self, title: str, text: str):
        super().__init__()
        self.title_text, self.text = title, text

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog compact") as dialog:
            yield DialogTitle(self.title_text)
            with NavScroll():
                yield Static(Text(self.text), id="notice-body")
            with Horizontal(classes="actions"):
                yield Button("Back", id="no")
        dialog.border_subtitle = "esc back"

    def on_mount(self) -> None:
        self.query_one("#no", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class ChoiceDialog(NavModal):
    """Pick one of several options, dismissed with its index or None."""

    BINDINGS = [Binding("escape", "cancel", "Back")]

    def __init__(self, title: str, options: List[str], current: int = 0):
        super().__init__()
        self.title_text, self.options, self.current = title, options, current

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog compact"):
            yield DialogTitle(self.title_text)
            yield NavOptionList(*self.options, id="choices")

    def on_mount(self) -> None:
        choices = self.query_one(OptionList)
        choices.highlighted = self.current
        choices.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_index)

    def action_cancel(self) -> None:
        self.dismiss(None)


class PortInputDialog(NavModal):
    """A new host port: a number, '-' removes the mapping, empty keeps it."""

    BINDINGS = [Binding("escape", "cancel", "Back")]

    def __init__(self, title: str):
        super().__init__()
        self.title_text = title
        self.error: Optional[str] = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog compact"):
            yield DialogTitle(self.title_text)
            yield NavInput(placeholder="host port, - removes the mapping", id="port")
            yield Label("", id="port-error", classes="error-text")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        value = event.value.strip()
        if value in ("", "-") or (value.isdigit() and 1 <= int(value) <= 65535):
            self.dismiss(value)
        else:
            self.query_one("#port-error", Label).update(f"'{value}' is not a port")

    def action_cancel(self) -> None:
        self.dismiss("")


class UserDialog(NavModal):
    """Name (for a new user) and password twice, dismissed with (name, password) or None."""

    BINDINGS = [Binding("escape", "cancel", "Back")]

    def __init__(self, title: str, name: str = "", check_name=None, weakness=None):
        super().__init__()
        self.title_text, self.fixed_name = title, name
        self.check_name, self.weakness = check_name, weakness

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield DialogTitle(self.title_text)
            if not self.fixed_name:
                yield NavInput(placeholder="user name: letters, digits, _ . -", id="user-name")
            yield NavInput(placeholder="password", password=True, id="user-password")
            yield NavInput(placeholder="repeat the password", password=True, id="user-repeat")
            yield Label("", id="user-hint")
            with Horizontal(classes="actions"):
                yield Button("Save", variant="primary", id="user-save")
                yield Button("Back", id="user-back")

    def on_mount(self) -> None:
        self.query(Input).first().focus()

    def values(self):
        name = self.fixed_name or self.query_one("#user-name", Input).value.strip()
        return name, self.query_one("#user-password", Input).value, self.query_one("#user-repeat", Input).value

    def problem(self) -> str:
        name, password, repeat = self.values()
        if not self.fixed_name and self.check_name:
            try:
                self.check_name(name)
            except Exception as err:   # UsersError, kept generic to stay UI-only
                return str(err)
        if not password:
            return "enter a password"
        if password != repeat:
            return "the passwords do not match"
        return ""

    def on_input_changed(self, event: Input.Changed) -> None:
        hint = self.query_one("#user-hint", Label)
        problem = self.problem()
        if problem:
            hint.update(Text(problem, style=theme.color("warn")))
            return
        weak = self.weakness(self.values()[1]) if self.weakness else None
        hint.update(Text(f"{glyphs.g('warn')} weak: {weak}" if weak else f"{glyphs.g('ok')} strong enough",
                         style=theme.color("warn") if weak else theme.color("ok")))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "user-repeat":
            self.save()
        else:
            self.focus_next()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "user-save":
            self.save()
        else:
            self.dismiss(None)

    def save(self) -> None:
        problem = self.problem()
        if problem:
            self.query_one("#user-hint", Label).update(Text(problem, style=f"bold {theme.color('error')}"))
            return
        name, password, _repeat = self.values()
        self.dismiss((name, password))

    def action_cancel(self) -> None:
        self.dismiss(None)


HIVE_PLACEHOLDER = "IPv4 or name the sensor reaches this HIVE on"
PROPOSAL_PAUSE = 0.4        # seconds without a key in the sensor field before the HIVE address is looked up


class HiveField:
    """The HIVE address field of the sensor dialogs: checked when it is left (and again as you type
    while it is marked), so an IPv6 address shows before Deploy / Save. Needs hive_id, hint_id and
    check_hive (None: no check)."""

    hive_id = hint_id = ""
    check_hive = None
    hive_marked = False

    def mark_hive(self) -> None:
        value = self.query_one(f"#{self.hive_id}", Input).value.strip()
        problem = ""
        if value and self.check_hive is not None:
            try:
                self.check_hive(value)
            except Exception as err:   # SensorsError, kept generic to stay UI-only
                problem = str(err)
        hint = self.query_one(f"#{self.hint_id}", Label)
        if problem:
            hint.update(Text(problem, style=f"bold {theme.color('error')}"))
        elif self.hive_marked:          # only its own mark goes, a problem of another field stays
            hint.update("")
        self.hive_marked = bool(problem)

    def hive_changed(self, event: Input.Changed) -> None:
        if event.input.id == self.hive_id and self.hive_marked:
            self.mark_hive()

    def on_input_blurred(self, event: Input.Blurred) -> None:
        if event.input.id == self.hive_id:
            self.mark_hive()


class SensorDialog(HiveField, NavModal):
    """Where a new sensor is, dismissed with a dict or None."""

    BINDINGS = [Binding("escape", "cancel", "Back")]
    hive_id, hint_id = "sensor-hive", "sensor-hint"

    def __init__(self, check_address=None, check_user=None, default_hive=None, check_hive=None):
        super().__init__()
        self.check_address, self.check_user, self.default_hive = check_address, check_user, default_hive
        # the HIVE address has a check of its own (no IPv6, what tpotinit takes as TPOT_HIVE_IP)
        self.check_hive = check_hive or check_address
        self.proposal_timer = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield DialogTitle("Deploy a sensor")
            yield Static(Text("T-Pot has to be installed on it already. The deployment runs in the terminal "
                              "(SSH key, sudo password) and reboots the sensor."), classes="hint")
            yield NavInput(placeholder="IP or name of the sensor", id="sensor-host")
            yield NavInput(placeholder="user T-Pot was installed with on the sensor", id="sensor-user")
            yield NavInput(placeholder=HIVE_PLACEHOLDER, id="sensor-hive")
            yield Checkbox("sudo on the sensor needs no password", id="sensor-nopass")
            yield Label("", id="sensor-hint")
            with Horizontal(classes="actions"):
                yield Button("Deploy", variant="primary", id="sensor-deploy")
                yield Button("Back", id="sensor-back")

    def on_mount(self) -> None:
        self.query_one("#sensor-host", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.hive_changed(event)
        if event.input.id == "sensor-host" and self.default_hive:
            # default_hive resolves the name and asks ip route: once after a pause in typing, in a thread
            if self.proposal_timer is not None:
                self.proposal_timer.stop()
                self.proposal_timer = None
            self.query_one("#sensor-hive", Input).placeholder = HIVE_PLACEHOLDER
            host = event.value.strip()
            if host:
                self.proposal_timer = self.set_timer(PROPOSAL_PAUSE, lambda: self.propose(host))

    @work(thread=True, exclusive=True, group="hive-proposal")
    def propose(self, host: str) -> None:
        try:
            proposal = self.default_hive(host)
        except Exception:      # a proposal only, the CLI looks again
            proposal = ""
        try:
            self.app.call_from_thread(self.proposed, host, proposal)
        except RuntimeError:   # the app is gone
            pass

    def proposed(self, host: str, proposal: str) -> None:
        if not self.is_mounted or self.query_one("#sensor-host", Input).value.strip() != host:
            return             # the dialog is closed or the host changed meanwhile: an old answer
        self.query_one("#sensor-hive", Input).placeholder = HIVE_PLACEHOLDER + (f" [{proposal}]" if proposal else "")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.focus_next()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "sensor-deploy":
            self.dismiss(None)
            return
        host = self.query_one("#sensor-host", Input).value.strip()
        user = self.query_one("#sensor-user", Input).value.strip()
        hive = self.query_one("#sensor-hive", Input).value.strip()
        try:
            if self.check_address:
                self.check_address(host)
                if hive and self.check_hive:
                    self.check_hive(hive)
            if self.check_user:
                self.check_user(user)
        except Exception as err:   # SensorsError, kept generic to stay UI-only
            self.query_one("#sensor-hint", Label).update(Text(str(err), style=f"bold {theme.color('error')}"))
            return
        self.dismiss({"host": host, "user": user, "hive": hive,
                      "nopass": self.query_one("#sensor-nopass", Checkbox).value})

    def action_cancel(self) -> None:
        self.dismiss(None)


class SensorEditDialog(HiveField, NavModal):
    """Where a registered sensor is (tpot sensors set), dismissed with a dict or None."""

    BINDINGS = [Binding("escape", "cancel", "Back")]
    hive_id, hint_id = "edit-hive", "edit-hint"

    def __init__(self, sensor, update=None, check_hive=None):
        super().__init__()
        self.sensor, self.update, self.check_hive = sensor, update, check_hive

    def compose(self) -> ComposeResult:
        sensor = self.sensor
        with Vertical(classes="dialog"):
            yield DialogTitle(f"Where {sensor.name} is")
            yield Static(Text("For sending it the certificate and for its SSH access; nothing is done on the "
                              "sensor itself."), classes="hint")
            yield NavInput(sensor.host or "", placeholder="IP or name of the sensor", id="edit-host")
            yield NavInput(sensor.ssh_user or "", placeholder="user T-Pot was installed with on the sensor",
                        id="edit-user")
            yield NavInput(str(sensor.ssh_port or ""), placeholder="SSH port (64295)", id="edit-port", type="integer")
            yield NavInput(sensor.hive_address or "", placeholder=HIVE_PLACEHOLDER, id="edit-hive")
            yield Label("", id="edit-hint")
            with Horizontal(classes="actions"):
                yield Button("Save", variant="primary", id="edit-save")
                yield Button("Back", id="edit-back")

    def on_mount(self) -> None:
        self.query_one("#edit-host", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.hive_changed(event)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "edit-save":
            self.dismiss(None)
            return
        values = {"host": self.query_one("#edit-host", Input).value.strip(),
                  "ssh_user": self.query_one("#edit-user", Input).value.strip(),
                  "ssh_port": self.query_one("#edit-port", Input).value.strip(),
                  "hive_address": self.query_one("#edit-hive", Input).value.strip()}
        try:
            if self.update:
                self.update(**values)
        except Exception as err:   # SensorsError, kept generic to stay UI-only
            self.query_one("#edit-hint", Label).update(Text(str(err), style=f"bold {theme.color('error')}"))
            return
        self.dismiss(values)

    def action_cancel(self) -> None:
        self.dismiss(None)


class HiveAddressDialog(HiveField, NavModal):
    """The address all registered sensors reach this HIVE on (tpot sensors hive-address), dismissed with a
    dict or None. propose (no argument) looks up the address this HIVE reaches them from, in a thread."""

    BINDINGS = [Binding("escape", "cancel", "Back")]
    hive_id, hint_id = "hive-address", "hive-address-hint"

    def __init__(self, current, propose=None, check_hive=None):
        super().__init__()
        self.current, self.propose, self.check_hive = list(current), propose, check_hive
        self.proposal = ""

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield DialogTitle("Change the HIVE address")
            with NavScroll():
                yield Static(Text(f"The sensors reach this HIVE on {', '.join(self.current) or 'no recorded address'}. "
                                  f"Each registered sensor gets the new address over SSH (sudo password) and restarts "
                                  f"T-Pot; the certificate is renewed if it does not cover the address. It runs in the "
                                  f"terminal."), classes="hint")
                yield Static("", id="hive-address-proposal", classes="hint")
                yield NavInput(placeholder=HIVE_PLACEHOLDER, id="hive-address")
                yield Checkbox("sudo on the sensors needs no password", id="hive-address-nopass")
                yield Label("", id="hive-address-hint")
            with Horizontal(classes="actions"):
                yield Button("Change", variant="primary", id="hive-address-change")
                yield Button("Back", id="hive-address-back")

    def on_mount(self) -> None:
        self.query_one("#hive-address-proposal").display = False
        self.query_one("#hive-address", Input).focus()
        if self.propose is not None:
            self.look_up()

    @work(thread=True, exclusive=True, group="hive-proposal")
    def look_up(self) -> None:
        try:
            proposal = self.propose() or ""
        except Exception:      # a proposal only
            proposal = ""
        try:
            self.app.call_from_thread(self.proposed, proposal)
        except RuntimeError:   # the app is gone
            pass

    def proposed(self, proposal: str) -> None:
        if not self.is_mounted:
            return
        self.proposal = proposal
        hint = self.query_one("#hive-address-proposal", Static)
        hint.update(Text(f"Suggested (leave the field empty to use it):\n{proposal}" if proposal else ""))
        hint.display = bool(proposal)

    def on_input_changed(self, event: Input.Changed) -> None:
        self.hive_changed(event)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.focus_next()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "hive-address-change":
            self.dismiss(None)
            return
        address = self.query_one("#hive-address", Input).value.strip() or self.proposal
        hint = self.query_one("#hive-address-hint", Label)
        if not address:
            hint.update(Text("Enter the address the sensors reach this HIVE on.",
                             style=f"bold {theme.color('error')}"))
            hint.scroll_visible(animate=False)
            return
        try:
            if self.check_hive is not None:
                self.check_hive(address)
        except Exception as err:   # SensorsError, kept generic to stay UI-only
            hint.update(Text(str(err), style=f"bold {theme.color('error')}"))
            hint.scroll_visible(animate=False)
            return
        self.dismiss({"address": address, "nopass": self.query_one("#hive-address-nopass", Checkbox).value})

    def action_cancel(self) -> None:
        self.dismiss(None)
