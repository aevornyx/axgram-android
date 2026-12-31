# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in ADDITIONAL_TERMS.md at the root of the repository.
# Adapted for AxGram Full stage UI hooks.
from typing import Any, List
import logging
from extera_utils import lifecycle
import ax_native_ui
_PARTIAL_PRIMITIVES = None
_PARTIAL_API = None


def _partial_primitives():
    global _PARTIAL_PRIMITIVES
    if _PARTIAL_PRIMITIVES is None:
        from java import jboolean, jbyte, jchar, jdouble, jfloat, jint, jlong, jshort
        _PARTIAL_PRIMITIVES = {
            "boolean": jboolean, "byte": jbyte, "char": jchar, "short": jshort,
            "int": jint, "long": jlong, "float": jfloat, "double": jdouble,
        }
    return _PARTIAL_PRIMITIVES


def _to_java_value(value: Any, java_type: Any) -> Any:
    if value is None or java_type is None:
        return value
    primitive = java_type.isPrimitive()
    name = java_type.getName()
    boxed = {
        "java.lang.Boolean": "boolean", "java.lang.Byte": "byte", "java.lang.Character": "char",
        "java.lang.Short": "short", "java.lang.Integer": "int", "java.lang.Long": "long",
        "java.lang.Float": "float", "java.lang.Double": "double",
    }.get(name)
    if not primitive and boxed is None:
        return value
    wrapper = _partial_primitives().get(name if primitive else boxed)
    if wrapper is None or not isinstance(value, (bool, int, float, str)):
        return value
    return wrapper(value)


def _partial_api():
    global _PARTIAL_API
    if _PARTIAL_API is not None:
        return _PARTIAL_API
    try:
        from com.exteragram.hook import ExteraHook, HookTarget, InstructionMatcher, Interceptor
        from java import dynamic_proxy, jarray
        from java.lang import Object as JavaObject
    except ImportError as e:
        raise RuntimeError("Missing exteraHook runtime") from e

    class _Interceptor(dynamic_proxy(Interceptor)):
        def __init__(self, plugin, callback, param_types, result_type):
            super().__init__()
            self._plugin = plugin
            self._callback = callback
            self._param_types = param_types
            self._result_type = result_type

        def intercept(self, chain):
            scope = getattr(self._plugin, "_lifecycle", None)
            if getattr(self._plugin, "_ax_detached", False) or (scope is not None and scope.stop_event.is_set()):
                return chain.proceed()
            wrapped = PartialChain(chain, self._param_types)
            try:
                with lifecycle.plugin_context(getattr(self._plugin, "_plugin_id", None)):
                    result = self._callback(wrapped)
            except Exception:
                if not wrapped.threw:
                    logging.exception("AxGram UI partial callback failed")
                raise
            return _to_java_value(result, self._result_type)

    _PARTIAL_API = {
        "ExteraHook": ExteraHook,
        "HookTarget": HookTarget,
        "InstructionMatcher": InstructionMatcher,
        "Interceptor": _Interceptor,
        "jarray": jarray,
        "Object": JavaObject,
    }
    return _PARTIAL_API


class PartialChain:
    """One interception of a partial hook.

    `this_object` is the receiver of the hooked call or the object that owns the field,
    `caller` is the `this` of the method that contains the hooked place (None in static methods),
    `args` are the call arguments, `[value]` for field writes and instruction hooks.
    `proceed()` runs the original instruction; `proceed(*args)` runs it with new arguments.
    """

    __slots__ = ("java", "threw", "_param_types")

    def __init__(self, chain, param_types):
        self.java = chain
        self.threw = False
        self._param_types = param_types

    @property
    def this_object(self) -> Any:
        return self.java.getThisObject()

    @property
    def caller(self) -> Any:
        return self.java.getCaller()

    @property
    def args(self) -> List[Any]:
        return list(self.java.getArgs())

    def arg(self, index: int) -> Any:
        return self.java.arg(index)

    def proceed(self, *args) -> Any:
        if not args:
            return self.java.proceed()
        if len(args) != len(self._param_types):
            raise TypeError(f"proceed() takes {len(self._param_types)} arguments, got {len(args)}")
        api = _partial_api()
        values = [_to_java_value(value, java_type) for value, java_type in zip(args, self._param_types)]
        return self.java.proceed(api["jarray"](api["Object"])(values))

    def throw_to_caller(self, throwable):
        self.threw = True
        self.java.throwToCaller(throwable)



class Binding:
    def __init__(self, handle):
        self.handle = handle

    def detach(self):
        self.handle.unhook()


def install(owner, kind, method, member, callback, occurrence, priority):
    if method is None or member is None and kind != "return":
        return None
    if not callable(callback):
        raise TypeError("Expected callback")
    if not isinstance(occurrence, int) or occurrence < -1:
        raise ValueError("Invalid occurrence")
    if getattr(owner, "_ax_detached", False):
        raise RuntimeError("Plugin is unloaded")
    if not ax_native_ui.supports(method):
        raise NotImplementedError("Expected an AxGram UI method")
    api = _partial_api()
    target = api["HookTarget"]
    matcher = api["InstructionMatcher"]
    if kind == "call":
        point = target.callSite(method, member, occurrence)
        params, result = list(member.getParameterTypes()), member.getReturnType()
    elif kind == "read":
        point = target.fieldRead(method, member, occurrence)
        params, result = [], member.getType()
    elif kind == "write":
        point = target.fieldWrite(method, member, occurrence)
        params, result = [member.getType()], None
    elif kind == "string":
        from java.lang import Class
        point = target.instruction(method, matcher.constString(member, occurrence))
        result = Class.forName("java.lang.String")
        params = [result]
    elif kind == "return":
        point = target.instruction(method, matcher.returnValue(occurrence))
        result = method.getReturnType()
        params = [result]
    else:
        raise ValueError(kind)
    builder = api["ExteraHook"].hook(point)
    if priority is not None:
        builder = builder.priority(int(priority))
    handle = builder.intercept(api["Interceptor"](owner, callback, params, result))
    if handle is None or not handle.isActive():
        raise RuntimeError("Partial hook inactive")
    hooks = owner.__dict__.setdefault("_ax_native_hooks", {})
    hooks[handle] = Binding(handle)
    if getattr(owner, "_ax_detached", False):
        hooks.pop(handle, None)
        handle.unhook()
        raise RuntimeError("Plugin unloaded during registration")
    return handle
