"""Run each test case in a fresh, restricted container."""

import json
import os
import selectors
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .submission_runner import (
    MISSING_FUNCTION,
    SUBMISSION_ERROR,
    UNSUPPORTED_RESULT,
    encode_value,
)

IMAGE = "python:3.13-slim"
MAX_ARGS = 4096
MAX_OUTPUT = 16_384
TIMEOUT = 5
RUNNER = Path(__file__).with_name("submission_runner.py").read_text(encoding="utf-8")


class JudgeUnavailable(Exception):
    pass


@dataclass(frozen=True)
class CaseFailure:
    message: str
    args: list
    expected: object
    actual: str | None = None


def run_case(source, args) -> tuple[str | None, bytes | None]:
    name = f"code-golf-{uuid4().hex}"
    command = [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "--pull=never",
        "-i",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--pids-limit=16",
        "--memory=64m",
        "--memory-swap=64m",
        "--cpus=0.5",
        "--ulimit=cpu=2:2",
        "--ulimit=nofile=64:64",
        "--log-driver=none",
        IMAGE,
        "python",
        "-I",
        "-B",
        "-c",
        RUNNER,
    ]
    with tempfile.TemporaryFile() as input_file:
        input_file.write(encode_value([source, args]))
        input_file.seek(0)
        try:
            process = subprocess.Popen(
                command,
                stdin=input_file,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            raise JudgeUnavailable from error

        stdout = process.stdout
        assert stdout is not None  # Popen was started with stdout=PIPE.
        try:
            deadline = time.monotonic() + TIMEOUT
            output = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(stdout, selectors.EVENT_READ)
                while True:
                    if not selector.select(max(0, deadline - time.monotonic())):
                        return "Time limit exceeded.", None
                    chunk = os.read(stdout.fileno(), 4096)
                    if not chunk:
                        break
                    output.extend(chunk)
                    if len(output) > MAX_OUTPUT:
                        return "Output limit exceeded.", None
                    if time.monotonic() >= deadline:
                        return "Time limit exceeded.", None

            status = process.wait(timeout=max(0, deadline - time.monotonic()))
            if status == 125:
                raise JudgeUnavailable
            if status == MISSING_FUNCTION:
                return "Define a callable named f.", None
            if status == UNSUPPORTED_RESULT:
                return "Return an integer, string, boolean, list, or None.", None
            if status == SUBMISSION_ERROR and output:
                detail = output.decode("utf-8", errors="replace")
                return f"Program exited with an error.\n\n{detail}", None
            if status:
                return "Program exited with an error.", None
            return None, bytes(output)
        except subprocess.TimeoutExpired:
            return "Time limit exceeded.", None
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
                try:
                    subprocess.run(
                        ["docker", "rm", "-f", name],
                        timeout=5,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                except (OSError, subprocess.TimeoutExpired) as error:
                    raise JudgeUnavailable from error
            stdout.close()


def judge(source, cases) -> CaseFailure | None:
    for number, case in enumerate(cases):
        args, expected = case["args"], case["expected"]
        error, output = run_case(source, args)
        case_name = f"hidden test {number}" if number else "the example"
        if error:
            return CaseFailure(f"Failed on {case_name}.\n\n{error}", args, expected)
        assert (
            output is not None
        )  # A successful run supplies its serialized return value.
        if output == encode_value(expected):
            continue
        try:
            actual = repr(json.loads(output))
        except (ValueError, RecursionError):
            return CaseFailure(
                f"Could not read the result on {case_name}.", args, expected
            )
        return CaseFailure(f"Wrong answer on {case_name}.", args, expected, actual)
    return None
