import json
import subprocess
from pathlib import Path

import pytest

from code_golf import load_challenges
from code_golf.judge import IMAGE, judge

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
    except OSError, subprocess.SubprocessError:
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
        ("add", "f=lambda a,b:a+b"),
        ("even", "f=lambda n:n%2==0"),
        ("vowels", "f=lambda s:sum(c in 'aeiouAEIOU' for c in s)"),
        ("spread", "f=lambda xs:max(xs)-min(xs)"),
        ("palindrome", "f=lambda s:s==s[::-1]"),
        ("digit-sum", "f=lambda n:sum(map(int,str(n)))"),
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
            "Return an integer, string, boolean, list, or None.",
        ),
        ("print(14)", {"args": [7], "expected": 14}, "Define a callable named f."),
        (
            "def f(): raise ValueError",
            {"args": [], "expected": None},
            "Program exited with an error.",
        ),
    ],
)
def test_return_contract(docker_image, source, case, error):
    assert judge(source, [case]) == error


def test_hidden_case_failure(docker_image):
    cases = [{"args": [7], "expected": 14}, {"args": [3], "expected": 6}]
    assert judge("f=lambda n:14", cases) == "Wrong answer on hidden test 1."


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
