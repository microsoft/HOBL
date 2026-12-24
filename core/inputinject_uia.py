# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

"""
UIA lookup and opt-in physical input using the already-loaded InputInject.

No WebDriver dependency or plugin lifecycle ownership. Constructing a driver or
looking up an element never changes focus or sends input.
"""

import json
import logging
import math
import time

from core import call_rpc


class NoSuchElementException(Exception):
    pass


class StaleElementReferenceException(Exception):
    pass


class TimeoutException(Exception):
    pass


class Keys:
    """
    Keys and their corresponding hexadecimal codes are defined that match the InteropWin
    """

    SHIFT = "\ue008"
    LEFT_SHIFT = SHIFT
    CONTROL = "\ue009"
    LEFT_CONTROL = CONTROL
    ALT = "\ue00a"
    LEFT_ALT = ALT
    META = "\ue03d"
    COMMAND = META
    ENTER = "\ue007"
    ESCAPE = "\ue00c"
    TAB = "\ue004"
    SPACE = "\ue00d"
    BACKSPACE = "\ue003"
    BACK_SPACE = BACKSPACE
    LEFT = "\ue012"
    ARROW_LEFT = LEFT
    UP = "\ue013"
    ARROW_UP = UP
    DOWN = "\ue015"
    ARROW_DOWN = DOWN
    RIGHT = "\ue014"
    ARROW_RIGHT = RIGHT
    DELETE = "\ue017"
    PAGE_UP = "\ue00e"
    PAGE_DOWN = "\ue00f"
    END = "\ue010"
    HOME = "\ue011"
    F1 = "\ue031"
    F2 = "\ue032"
    F3 = "\ue033"
    F4 = "\ue034"
    F5 = "\ue035"
    F6 = "\ue036"
    F7 = "\ue037"
    F8 = "\ue038"
    F9 = "\ue039"
    F10 = "\ue03a"


class By:
    NAME = "name"
    CLASS_NAME = "class name"
    XPATH = "xpath"
    ACCESSIBILITY_ID = "accessibility id"


class WebDriverWait:
    """
    Small explicit wait; the familiar name does not create a WebDriver.

    Only missing elements are ignored by default, as in the original scenario.
    A deadline caps each lookup's transport timeout, not the remote provider's
    execution. An unresponsive provider may continue after the client times out.
    """

    def __init__(self, driver, timeout, poll_frequency=0.5,
                 ignored_exceptions=(NoSuchElementException,)):
        self.driver = driver
        self.timeout = float(timeout)
        self.poll_frequency = float(poll_frequency) or 0.5
        if (not math.isfinite(self.timeout) or self.timeout < 0 or
                not math.isfinite(self.poll_frequency) or self.poll_frequency < 0):
            raise ValueError("Timeout/poll_frequency must be finite and nonnegative.")
        self.ignored_exceptions = tuple(ignored_exceptions)

    def until(self, condition, message=""):
        end = time.monotonic() + self.timeout
        driver = self.driver._driver
        previous = driver._deadline
        driver._deadline = min(previous, end) if previous is not None else end
        last_error = None
        try:
            while True:
                try:
                    result = condition(self.driver)
                    if result:
                        return result
                except self.ignored_exceptions as error:
                    last_error = error
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise TimeoutException(message or "UIA presence wait timed out.") from last_error
                time.sleep(min(self.poll_frequency, remaining))
        finally:
            driver._deadline = previous


class EC:
    @staticmethod
    def presence_of_element_located(locator):
        return lambda context: context.find_element(*locator)

    @staticmethod
    def element_to_be_clickable(locator):
        def condition(context):
            element = context.find_element(*locator)
            return element if element.is_displayed() and element.is_enabled() else False
        return condition

    @staticmethod
    def visibility_of_element_located(locator):
        def condition(context):
            try:
                element = context.find_element(*locator)
            except StaleElementReferenceException:
                return False
            return element if element.is_displayed() else False
        return condition

    @staticmethod
    def invisibility_of_element_located(locator):
        def condition(context):
            try:
                return not context.find_element(*locator).is_displayed()
            except (NoSuchElementException, StaleElementReferenceException):
                return True
        return condition


class InputInjectUIAError(RuntimeError):
    """
    An RPC/protocol failure or an explicitly unsupported/failed UIA query.
    """


class UiaProviderFailure(InputInjectUIAError):
    """The app's UIA provider failed the query, e.g. while a popup was being added."""


class _SearchContext:
    _find_by_suffixes = {
        "name": "name",
        "class_name": "class name",
        "accessibility_id": "accessibility id",
        "xpath": "xpath",
        "tag_name": "tag name",
    }

    def find_element(self, by="name", value=None):
        return self._driver._find(by, value, self._search_scope, multiple=False)

    def find_elements(self, by="name", value=None):
        return self._driver._find(by, value, self._search_scope, multiple=True)

    def __getattr__(self, name):
        # Preserve the familiar legacy locator spellings without a WebDriver.
        for prefix, finder in (("find_element_by_", self.find_element),
                               ("find_elements_by_", self.find_elements)):
            if name.startswith(prefix):
                strategy = self._find_by_suffixes.get(name[len(prefix):])
                if strategy is not None:
                    return lambda value: finder(strategy, value)
        raise AttributeError(f"{type(self).__name__!s} has no attribute {name!r}")

    @property
    def page_source(self):
        result = self._driver._request("GetPageSource", self._search_scope)
        source = result.get("Source")
        if not isinstance(source, str):
            raise InputInjectUIAError("GetPageSource returned no XML string.")
        return source


class UiaDriver(_SearchContext):
    """Lookup API using an InputInject instance loaded by the owning scenario.

    Example: UiaDriver(scenario.dut_ip, scenario.rpc_port).
    The wrapper never loads, reloads, or disposes the shared plugin.
    """

    def __init__(self, host, port=8000, timeout=1800, window_handle=None,
                 scenario=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.scenario = scenario
        self._closed = False
        # WinAppDriver closed apps its session launched on quit(); _launchUia sets this.
        self.close_on_quit = False
        self._implicit_wait = 0.0
        self._deadline = None
        self.window_handle = window_handle
        self._driver = self
        self._search_scope = "desktop"
        if window_handle is not None:
            if (not isinstance(window_handle, int) or
                    isinstance(window_handle, bool) or window_handle <= 0):
                raise ValueError("window_handle must be a positive decimal HWND integer.")
            self._search_scope = f"window:{window_handle}"

    def with_window(self, window_handle):
        return type(self)(self.host, self.port, self.timeout,
                          window_handle=window_handle, scenario=self.scenario)

    def implicitly_wait(self, seconds):
        seconds = float(seconds)
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("Implicit wait must be finite and nonnegative.")
        self._implicit_wait = seconds

    def _plugin(self, method, *args):
        if self._closed:
            raise InputInjectUIAError("This Python driver has been detached.")
        timeout = self.timeout
        if self._deadline is not None:
            # timeout = min(timeout, max(0.001, self._deadline - time.monotonic()))
            # Give the last poll time to return so an expired wait ends in Timeout/NotFound.
            timeout = min(timeout, max(5.0, self._deadline - time.monotonic()))
        response_text = call_rpc.plugin_call(
            self.host, self.port, "InputInject", method, *args, timeout=timeout,
        )
        # call_rpc returns "CALLBACK" when its timeout expires before any reply.
        if response_text == "CALLBACK":
            raise InputInjectUIAError(
                f"InputInject {method} {list(args)} got no reply within {timeout:.1f}s.")
        try:
            response = json.loads(response_text)
        except (TypeError, ValueError) as error:
            # raise InputInjectUIAError("InputInject returned no valid JSON RPC response.") from error
            raise InputInjectUIAError(
                f"InputInject {method} returned no valid JSON RPC response: {str(response_text)[:200]!r}") from error
        if not isinstance(response, dict):
            raise InputInjectUIAError("Unexpected RPC response envelope.")
        if response.get("error") is not None:
            raise InputInjectUIAError(f"InputInject RPC failed: {response['error']}")
        if "result" not in response:
            # Tap/MoveTo/MoveBy return void; SimpleRemote may omit its null result field.
            # if method == "Tap":
            if method in ("Tap", "MoveTo", "MoveBy"):
                return None
            raise InputInjectUIAError("InputInject returned no RPC result.")
        return response["result"]

    def _request(self, method, *args):
        result = self._plugin(method, *args)
        if not isinstance(result, dict) or not isinstance(result.get("Success"), bool):
            raise InputInjectUIAError("Unexpected UIA result envelope.")
        if not result["Success"]:
            code = result.get("ErrorCode", "UnknownError")
            message = f"{code}: {result.get('Message', '')}"
            if code == "NotFound":
                raise NoSuchElementException(message)
            if code == "StaleElementReference":
                raise StaleElementReferenceException(message)
            if code == "ProviderFailure":
                raise UiaProviderFailure(message)
            raise InputInjectUIAError(message)
        return result

    def _find(self, by, value, search_scope, multiple):
        if by not in self._find_by_suffixes.values():
            raise ValueError(f"Unsupported locator strategy: {by!r}")
        if not isinstance(value, str) or not value.strip():
            raise ValueError("A nonempty locator string is required.")
        previous = self._deadline
        end = time.monotonic() + self._implicit_wait
        deadline = end if previous is None else min(end, previous)
        # A zero implicit wait must still allow one ordinary RPC.
        self._deadline = previous if self._implicit_wait == 0 else deadline
        provider_retries = 3
        try:
            while True:
                try:
                    result = self._request("FindElements" if multiple else "FindElement",
                                           by, value, search_scope)
                    matches = result.get("Elements")
                    if not isinstance(matches, list) or (not multiple and len(matches) != 1):
                        raise InputInjectUIAError("Unexpected UIA element list.")
                    elements = [UiaElement(self, snapshot) for snapshot in matches]
                    if elements or not multiple:
                        return elements if multiple else elements[0]
                except NoSuchElementException:
                    if multiple:
                        raise  # FindElements must return an empty list, not NotFound.
                    if time.monotonic() >= deadline:
                        raise
                except UiaProviderFailure as error:
                    if provider_retries == 0:
                        raise
                    provider_retries -= 1
                    logging.warning(f"UIA search {value!r} hit {error}; retrying.")
                    time.sleep(0.5)
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                time.sleep(min(0.5, remaining))
        finally:
            self._deadline = previous

    def _tap_element(self, element, primary):
        if not isinstance(element, UiaElement) or element._driver is not self:
            raise ValueError("The element must belong to this driver.")
        if not element.is_enabled() or not element.is_displayed():
            raise InputInjectUIAError("Cannot click a disabled/offscreen element.")
        if not all(math.isfinite(value) for value in element.rect.values()):
            raise InputInjectUIAError("Cannot click an element with nonfinite bounds.")
        # GetScreenInfo has no monitor origins, so only a single display is supported.
        scenario = self.scenario
        try:
            width, height = map(float, scenario._get_screen_size(0))
            scale = float(scenario._get_screen_scale(0))
        except (TypeError, ValueError) as error:
            raise InputInjectUIAError("Invalid GetScreenInfo geometry.") from error
        if sum(w is not None for w in scenario.screen_width) != 1:
            raise NotImplementedError(
                "Physical UIA input supports one connected (primary) display only; "
                "GetScreenInfo does not expose monitor origins/primary index.")
        x, y = element.click_point["x"], element.click_point["y"]
        if (not all(math.isfinite(v) for v in (width, height, scale, x, y)) or
                width <= 0 or height <= 0 or scale <= 0 or
                not (0 <= x < width and 0 <= y < height)):
            raise InputInjectUIAError("UIA click point is outside the primary physical display.")
        # UIA bounds are already in Tap's pixel space; RPC dispatch needs every optional argument.
        # self._plugin("Tap", int(x), int(y), 100, primary, 0, False,
        #          "", 0, 0, 10, 10, 1000, 60)
        self._plugin("Tap", int(x), int(y), 100, primary, 0, False,
                 "", 0, 0, 10, 10, 1000, 60, False)

    def click(self, element):
        self._tap_element(element, primary=True)

    def context_click(self, element):
        self._tap_element(element, primary=False)

    def move_to_element(self, element, move_cursor=False):
        if not isinstance(element, UiaElement) or element._driver is not self:
            raise ValueError("The element must belong to this driver.")
        point = element.click_point
        self._plugin("MoveTo", int(point["x"]), int(point["y"]), 0, move_cursor)

    def move_by_offset(self, dx, dy, move_cursor=False):
        # Without move_cursor the distance follows pointer speed/acceleration; direction is exact.
        self._plugin("MoveBy", int(dx), int(dy), move_cursor)

    def send_keys(self, *values):
        if self._closed:
            raise InputInjectUIAError("This Python driver has been detached.")
        if self.scenario is None:
            raise NotImplementedError("Physical typing requires the owning Scenario.")
        self.scenario._send_text("".join(values))

    def maximize_window(self):
        # Use existing InputInject maximization of the foreground window.
        
        if self._closed:
            raise InputInjectUIAError("This Python driver has been detached.")
        if self.scenario is None:
            raise NotImplementedError("Window maximization requires the owning Scenario.")
        self.scenario._send_window_maximize()

    def close(self, process_name=None):
        """Close this driver's window via UIA WindowPattern; on failure, _kill process_name if given."""
        if self._search_scope == "desktop":
            # logging.info("UiaDriver.close(): desktop search scope has no window to close; ignored.")
            return
        try:
            self._request("CloseWindow", self._search_scope)
        except (InputInjectUIAError, StaleElementReferenceException) as error:
            if process_name is None or self.scenario is None:
                raise
            logging.info(f"UiaDriver.close() failed ({error}); killing {process_name}.")
            self.scenario._kill(process_name)

    def quit(self):
        # Detach only this Python context; never dispose the shared plugin.
        if self.close_on_quit and not self._closed:
            try:
                self.close()
            except Exception as error:
                logging.debug(f"UiaDriver.quit(): close failed ({error}).")
        self._closed = True


class UiaElement(_SearchContext):
    """
    Lookup-time metadata; physical actions explicitly opt into snapshot input.

    Bounds can become stale after layout changes. Re-find before acting on a
    moved element; the current UIA schema has no refresh/focus/action method.
    """

    def __init__(self, driver, snapshot):
        try:
            token = snapshot["ElementId"]
            bounds = snapshot["Bounds"]
            point = snapshot["ClickPoint"]
            self.rect = {key.lower(): float(bounds[key])
                         for key in ("X", "Y", "Width", "Height")}
            self.click_point = {key.lower(): float(point[key]) for key in ("X", "Y")}
        except (KeyError, TypeError, ValueError) as error:
            raise InputInjectUIAError("Malformed UIA element snapshot.") from error
        if not isinstance(token, str) or not token.startswith("uia:"):
            raise InputInjectUIAError("Missing UIA element context token.")
        self._driver = driver
        self._search_scope = token
        self._snapshot = dict(snapshot)

    @property
    def id(self):
        return self._search_scope

    @property
    def text(self):
        return self._snapshot["Name"]

    @property
    def location(self):
        return {key: self.rect[key] for key in ("x", "y")}

    @property
    def size(self):
        return {key: self.rect[key] for key in ("width", "height")}

    def is_enabled(self):
        return self._snapshot["IsEnabled"]

    def is_displayed(self):
        return (not self._snapshot["IsOffscreen"] and
                self.rect["width"] > 0 and self.rect["height"] > 0)

    def click(self):
        self._driver._tap_element(self, primary=True)

    def context_click(self):
        self._driver._tap_element(self, primary=False)

    def send_keys(self, *values):
        # No UIA SetFocus is exposed, so click the element to focus it before typing.
        text = "".join(values)
        driver = self._driver
        if driver.scenario is None:
            raise NotImplementedError("Physical typing requires the owning Scenario.")
        self.click()
        driver.scenario._send_text(text)

    def clear(self):
        # No UIA ValuePattern is exposed, so select all and delete with physical input.
        driver = self._driver
        if driver.scenario is None:
            raise NotImplementedError("Physical typing requires the owning Scenario.")
        self.click()
        driver.scenario._send_text(Keys.CONTROL + "a" + Keys.CONTROL + Keys.DELETE)

    def is_selected(self):
        # WinAppDriver order: SelectionItem.IsSelected, then ToggleState == On.
        # State is captured at lookup time; re-find after clicking to read it again.
        selected = self._snapshot.get("IsSelected")
        if selected is not None:
            return selected
        return self._snapshot.get("ToggleState") == "On"

    def get_attribute(self, name):
        # supported = {"Name", "ClassName", "AutomationId", "ControlType",
        #              "ProcessId", "NativeWindowHandle", "IsEnabled", "IsOffscreen",
        #              "ToggleState", "IsSelected"}
        supported = {"Name", "ClassName", "AutomationId", "ControlType",
                     "ProcessId", "NativeWindowHandle", "IsEnabled", "IsOffscreen",
                     "ToggleState", "Toggle.ToggleState", "IsSelected"}
        if name not in supported:
            raise NotImplementedError(f"Snapshot attribute {name!r} is not supported.")
        if name == "Toggle.ToggleState":
            name = "ToggleState"
        value = self._snapshot.get(name)
        if value is None:
            return None
        if name == "ToggleState":
            # WinAppDriver reports the numeric enum: 0 Off, 1 On, 2 Indeterminate.
            return {"Off": "0", "On": "1", "Indeterminate": "2"}.get(value, str(value))
        if isinstance(value, bool):
            return str(value).lower()
        return str(value)