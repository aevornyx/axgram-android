from dataclasses import dataclass
from typing import Callable, List


@dataclass
class Header:
    type = "header"
    text: str


@dataclass
class Divider:
    type = "divider"
    text: str = ""


@dataclass
class Text:
    type = "text"
    text: str
    subtext: str = ""
    icon: str = ""
    accent: bool = False
    red: bool = False
    on_click: Callable = None
    create_sub_fragment: Callable = None
    on_long_click: Callable = None
    link_alias: str = ""


@dataclass
class Switch:
    type = "switch"
    key: str
    text: str
    default: bool
    subtext: str = ""
    icon: str = ""
    on_change: Callable = None
    on_long_click: Callable = None
    link_alias: str = ""


@dataclass
class Input:
    type = "input"
    key: str
    text: str
    default: str = ""
    subtext: str = ""
    icon: str = ""
    on_change: Callable = None
    on_long_click: Callable = None
    link_alias: str = ""


@dataclass
class Selector:
    type = "selector"
    key: str
    text: str
    default: int
    items: List[str]
    icon: str = ""
    on_change: Callable = None
    on_long_click: Callable = None
    link_alias: str = ""
    subtext: str = ""


@dataclass
class EditText:
    type = "edit_text"
    key: str
    hint: str
    default: str = ""
    multiline: bool = False
    max_length: int = 0
    mask: str = ""
    on_change: Callable = None


@dataclass
class Custom:
    type = "custom"
    item: object = None
    view: object = None
    factory: object = None
    factory_args: object = None
    on_click: Callable = None
    on_long_click: Callable = None
    create_sub_fragment: Callable = None
    link_alias: str = ""


class SimpleSettingFactory:
    def __init__(self, create_view, bind_view, *, is_clickable=False, is_shadow=False,
                 create_item=None, on_click=None, on_long_click=None, attached_view=None,
                 equals=None, content_equals=None):
        self.create_view = create_view
        self.bind_view = bind_view
        self.is_clickable = is_clickable
        self.is_shadow = is_shadow
        self.create_item = create_item
        self.on_click = on_click
        self.on_long_click = on_long_click
        self.attached_view = attached_view
        self.equals = equals
        self.content_equals = content_equals
        self._native = None
        self._released = False
        from extera_utils import lifecycle
        scope = lifecycle.capture_scope()
        if scope is not None:
            scope.register_cleanup(self.release)

    def _ensure_native(self):
        if self._released:
            raise RuntimeError("Released setting factory")
        if self._native is None:
            try:
                from android.os import Build
            except ImportError:
                return None
            if Build.VERSION.SDK_INT < 26:
                return None
            from ._native_factory import NativeSettingFactory
            self._native = NativeSettingFactory(self.create_view, self.bind_view,
                create_item=self.create_item, is_clickable=self.is_clickable,
                is_shadow=self.is_shadow, on_click=self.on_click, on_long_click=self.on_long_click,
                attached_view=self.attached_view, equals=self.equals, content_equals=self.content_equals)
        return self._native

    @property
    def instance(self):
        native = self._ensure_native()
        return native.instance if native else self

    @property
    def java(self):
        native = self._ensure_native()
        return native.instance.java if native else self

    def release(self):
        if self._released:
            return False
        self._released = True
        native, self._native = self._native, None
        return native.release() if native else True

    def __call__(self, *args, create_sub_fragment=None, link_alias=None):
        native = self._ensure_native()
        if native is None:
            return Custom(factory=self, factory_args=args, link_alias=link_alias,
                          create_sub_fragment=create_sub_fragment)
        row = native(*args, create_sub_fragment=create_sub_fragment, link_alias=link_alias)
        row._ax_owner = self
        return row
