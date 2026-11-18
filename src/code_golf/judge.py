"""Run each test case in a fresh, restricted container."""

import os
import selectors
import subprocess
import tempfile
import time
from uuid import uuid4

IMAGE = "python:3.13-slim"
MAX_OUTPUT = 16_384
TIMEOUT = 5


class JudgeUnavailable(Exception):
    pass


def run_case(source, stdin):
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
        source,
    ]
    with tempfile.TemporaryFile() as input_file:
        input_file.write(stdin.encode("utf-8"))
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


def judge(source, cases):
    for number, case in enumerate(cases, 1):
        error, output = run_case(source, case["input"])
        if error:
            return error
        expected = case["output"].encode("utf-8")
        if output.removesuffix(b"\n") != expected.removesuffix(b"\n"):
            return f"Wrong answer on test {number}."
    return None
