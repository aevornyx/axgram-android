# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in EXTERAGRAM_ADDITIONAL_TERMS.md at the root of the repository.

# AxGram registered UI members only.
__all__ = ["java_class", "get_method", "get_constructor", "get_field", "get_static_private_field", "find_class", "get_private_field", "set_private_field"]
from extera_utils.keywords import sdk_keywords


def find_class(class_name):
    """Resolve a Java class in the running AxGram process."""
    if class_name.startswith("org.telegram.messenger.CodeHighlighting"):
        class_name = class_name.replace("org.telegram.messenger.", "org.telegram.utils.code.highlight.", 1)
    from java.lang import Class, ClassNotFoundException
    from org.telegram.messenger import ApplicationLoader

    try:
        loader = ApplicationLoader.applicationContext.getClassLoader()
        return Class.forName(class_name, False, loader)
    except ClassNotFoundException:
        return None


def _telegram_ui_field(obj, name):
    from java.lang import NoSuchFieldException

    cls = obj.getClass()
    while cls is not None and str(cls.getName()).startswith("org.telegram.ui."):
        try:
            field = cls.getDeclaredField(name)
            field.setAccessible(True)
            return field
        except NoSuchFieldException:
            cls = cls.getSuperclass()
    return None


def get_private_field(obj, field_name):
    field = None if obj is None else _telegram_ui_field(obj, field_name)
    return None if field is None else field.get(obj)


@sdk_keywords(new_value="value")
def set_private_field(obj, field_name, value):
    field = None if obj is None else _telegram_ui_field(obj, field_name)
    if field is None:
        return False
    field.set(obj, value)
    return True


@sdk_keywords(clazz="cls", field_name="name")
def get_static_private_field(cls, name):
    """Only numeric layout constants in Telegram UI adapters are exposed."""
    if not isinstance(name, str) or not name.startswith("VIEW_TYPE_") or not name.isidentifier():
        return None
    if not hasattr(cls, "getDeclaredField"):
        cls = cls.getClass()
    if not str(cls.getName()).startswith("org.telegram.ui."):
        return None
    from java.lang import NoSuchFieldException
    from java.lang.reflect import Modifier
    try:
        field = cls.getDeclaredField(name)
    except NoSuchFieldException:
        return None
    flags = field.getModifiers()
    if Modifier.isStatic(flags) and Modifier.isFinal(flags) and str(field.getType().getName()) == "int":
        field.setAccessible(True)
        return field.getInt(None)
    return None


_PRIMITIVE_BOXES = {
    "boolean": "java.lang.Boolean", "byte": "java.lang.Byte", "char": "java.lang.Character",
    "short": "java.lang.Short", "int": "java.lang.Integer", "long": "java.lang.Long",
    "float": "java.lang.Float", "double": "java.lang.Double", "void": "java.lang.Void",
}


def _class_for_name(name):
    from java import jclass
    from java.lang import Class as _JavaLangClass
    base = name.strip()
    if base.startswith("org.telegram.messenger.CodeHighlighting"):
        base = base.replace("org.telegram.messenger.", "org.telegram.utils.code.highlight.", 1)
    dimensions = 0
    while base.endswith("[]"):
        base = base[:-2].rstrip()
        dimensions += 1
    if base in _PRIMITIVE_BOXES:
        java_class = jclass(_PRIMITIVE_BOXES[base]).TYPE
    else:
        loader = jclass("org.telegram.messenger.ApplicationLoader").applicationContext.getClassLoader()
        java_class = _JavaLangClass.forName(base, False, loader)
    array = jclass("java.lang.reflect.Array")
    for _ in range(dimensions):
        java_class = array.newInstance(java_class, 0).getClass()
    return java_class



def java_class(clazz):
    try:
        if isinstance(clazz, str):
            return _class_for_name(clazz)
        if hasattr(clazz, "getDeclaredMethods"):
            return clazz
        if isinstance(clazz, type) and hasattr(clazz, "getClass"):
            return clazz.getClass()
    except Exception:
        return None
    return None


def _registered(clazz, name, params):
    from method_hooks import UI_METHODS
    owner = java_class(clazz)
    if owner is None:
        return None
    types = [java_class(t) for t in params]
    if any(t is None for t in types):
        return None
    names = tuple(str(t.getName()) for t in types)
    if (str(owner.getName()), name, names) not in UI_METHODS:
        return None
    ctor = name == "<init>"
    candidates = owner.getDeclaredConstructors() if ctor else owner.getDeclaredMethods()
    for candidate in candidates:
        if not ctor and str(candidate.getName()) != name:
            continue
        if tuple(str(t.getName()) for t in candidate.getParameterTypes()) == names:
            return candidate
    return None


def get_method(clazz, method_name, *param_types):
    return _registered(clazz, method_name, param_types)


def get_constructor(clazz, *param_types):
    return _registered(clazz, "<init>", param_types)


def get_field(clazz, field_name):
    from java.lang import NoSuchFieldException
    owner = java_class(clazz)
    while owner is not None and str(owner.getName()).startswith("org.telegram.ui."):
        try:
            return owner.getDeclaredField(field_name)
        except NoSuchFieldException:
            owner = owner.getSuperclass()
    return None
