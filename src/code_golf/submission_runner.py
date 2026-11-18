"""Container entry point for one function call."""

import json
import os
import sys

MISSING_FUNCTION = 20
UNSUPPORTED_RESULT = 21
SUBMISSION_ERROR = 22


def is_supported_value(value: object) -> bool:
    if type(value) is list:
        return all(is_supported_value(item) for item in value)
    return value is None or type(value) in (bool, int, str)


def encode_value(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def main() -> int:
    source, args = json.load(sys.stdin)
    namespace = {"__name__": "__submission__"}

    # Keep the return channel separate from anything the submission prints.
    with os.fdopen(os.dup(1), "wb") as output, open(os.devnull, "wb") as discard:
        os.dup2(discard.fileno(), 1)
        try:
            exec(compile(source, "<submission>", "exec"), namespace)
            function = namespace.get("f")
            if not callable(function):
                return MISSING_FUNCTION
            result = function(*args)
            if not is_supported_value(result):
                return UNSUPPORTED_RESULT
            output.write(encode_value(result))
        except BaseException:
            return SUBMISSION_ERROR
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
