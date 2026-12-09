import json
import subprocess
from pathlib import Path

import pytest

from code_golf import load_challenges
from code_golf.judge import IMAGE, CaseFailure, judge

CHALLENGES = Path(__file__).parents[1] / "src" / "code_golf" / "challenges.json"


@pytest.fixture(scope="module")
def docker_image():
    try:
        subprocess.run(
            ["docker", "image", "inspect", IMAGE],
            check=True,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Docker and the judge image are required")


@pytest.mark.parametrize(
    ("challenge_id", "source"),
    [
        ("double", "f=lambda n:n*2"),
        ("reverse", "def f(s):return s[::-1]"),
        (
            "fizzbuzz",
            "f=lambda n:['Fizz'*(i%3==0)+'Buzz'*(i%5==0) or i for i in range(1,n+1)]",
        ),
        (
            "rotate",
            "def f(xs,k):\n if not xs:return []\n k%=len(xs)\n return xs[k:]+xs[:k]",
        ),
        ("transpose", "f=lambda rows:list(map(list,zip(*rows)))"),
        ("singletons", "f=lambda xs:[x for x in xs if xs.count(x)==1]"),
        (
            "runs",
            "from itertools import groupby\ndef f(s):\n return [[char,len(list(run))] for char,run in groupby(s)]",
        ),
        (
            "brackets",
            "def f(s):\n"
            " stack=[]\n"
            " pairs={')':'(',']':'[','}':'{'}\n"
            " for char in s:\n"
            "  if char not in pairs:stack.append(char)\n"
            "  elif not stack or stack.pop()!=pairs[char]:return False\n"
            " return not stack",
        ),
        (
            "intervals",
            "def f(intervals):\n"
            " merged=[]\n"
            " for start,end in sorted(intervals):\n"
            "  if merged and start<=merged[-1][1]:\n"
            "   merged[-1][1]=max(end,merged[-1][1])\n"
            "  else:merged.append([start,end])\n"
            " return merged",
        ),
    ],
)
def test_sample_challenges(docker_image, challenge_id, source):
    challenge = load_challenges(CHALLENGES)[challenge_id]
    assert judge(source, [challenge["example"], *challenge["tests"]]) is None


@pytest.mark.parametrize(
    ("source", "case", "error"),
    [
        ("f=lambda a,b:[a,b]", {"args": [2, 3], "expected": [2, 3]}, None),
        ("f=lambda a:a", {"args": [["東京", None]], "expected": ["東京", None]}, None),
        ("print('debug');f=lambda:True", {"args": [], "expected": True}, None),
        (
            "f=lambda:[True]",
            {"args": [], "expected": [1]},
            "Wrong answer on the example.",
        ),
        (
            "f=lambda:(1,)",
            {"args": [], "expected": [1]},
            "Failed on the example.\n\nReturn an integer, string, boolean, list, or None.",
        ),
        (
            "print(14)",
            {"args": [7], "expected": 14},
            "Failed on the example.\n\nDefine a callable named f.",
        ),
        (
            "def f(): raise ValueError",
            {"args": [], "expected": None},
            "Failed on the example.\n\nProgram exited with an error.\n\nLine 1: ValueError",
        ),
        (
            "def f():\n return 1/0",
            {"args": [], "expected": None},
            "Failed on the example.\n\nProgram exited with an error.\n\n"
            "Line 2: ZeroDivisionError: division by zero",
        ),
        (
            "def f(: pass",
            {"args": [], "expected": None},
            "Failed on the example.\n\nProgram exited with an error.\n\n"
            "Line 1: SyntaxError: invalid syntax",
        ),
    ],
)
def test_return_contract(docker_image, source, case, error):
    failure = judge(source, [case])
    assert (failure.message if failure else None) == error


def test_hidden_case_failure(docker_image):
    cases = [
        {"args": [7], "expected": 14},
        {"args": [3], "expected": 6},
        {"args": [8], "expected": 16},
    ]
    assert judge("f=lambda n:14 if n==7 else None", cases) == CaseFailure(
        "Wrong answer on hidden test 1.", [3], 6, "None"
    )


def test_hidden_case_exception(docker_image):
    cases = [{"args": [7], "expected": 14}, {"args": [0], "expected": 0}]
    source = "def f(n):\n return 98//n"
    assert judge(source, cases) == CaseFailure(
        "Failed on hidden test 1.\n\nProgram exited with an error.\n\n"
        "Line 2: ZeroDivisionError: integer division or modulo by zero",
        [0],
        0,
    )


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ({"input": "7", "output": "14"}, "cases need args and expected"),
        ({"args": 7, "expected": 14}, "needs an args list"),
        ({"args": [7], "expected": [14.0]}, "needs an args list"),
        ({"args": ["x" * 4096], "expected": None}, "oversized test case"),
    ],
)
def test_invalid_challenge_case(tmp_path, case, message):
    challenges = json.loads(CHALLENGES.read_text(encoding="utf-8"))
    challenges[0]["example"] = case
    path = tmp_path / "challenges.json"
    path.write_text(json.dumps(challenges), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_challenges(path)
