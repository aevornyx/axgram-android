"""Accept SDK and existing AxGram keyword spellings without silently overriding values."""
from functools import wraps


def sdk_keywords(**aliases):
    def adapt(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            for source, target in aliases.items():
                if source in kwargs:
                    if target in kwargs:
                        raise TypeError(f"{fn.__name__}: both {source} and {target} supplied")
                    kwargs[target] = kwargs.pop(source)
            return fn(*args, **kwargs)
        return wrapped
    return adapt
