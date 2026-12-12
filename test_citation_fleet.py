"""Each kind of drift is reported, and a partial answer is an error."""

import json
import subprocess
import unittest
from unittest import mock

import citation_fleet as fleet


def cff(version="1.2.3", day="2026-12-01"):
    lines = ["cff-version: 1.2.0"]
    if version:
        lines.append(f'version: "{version}"')
    if day:
        lines.append(f'date-released: "{day}"')
    return "\n".join(lines) + "\n"


def repo(text=None, tag="v1.2.3", published="2026-12-01T10:00:00Z", tagged=None, tags=1):
    return {
        "name": "r", "isFork": False, "isArchived": False, "isEmpty": False, "stargazerCount": 0,
        "object": {"text": text} if text else None,
        "latestRelease": {"tagName": tag, "publishedAt": published} if tag else None,
        "tagged": {"text": tagged} if tagged else None,
        "releases": {"totalCount": 1}, "refs": {"totalCount": tags},
    }


def answer(nodes, total=None, code=0):
    page = {"totalCount": len(nodes) if total is None else total,
            "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}
    body = json.dumps({"data": {"repositoryOwner": {"repositories": page}}})
    return subprocess.CompletedProcess([], code, stdout=body, stderr="refused" if code else "")


class Judge(unittest.TestCase):
    def test_states(self):
        cases = {
            "ok": [repo(cff()), repo(cff("1.2.3"), tag="name-v1.2.3")],
            "proven": [repo(cff(), tagged=cff())],
            "tagged": [repo(cff(), tagged=cff("1.2.2")), repo(cff(), tagged="cff-version: 1.2.0\n")],
            "near": [repo(cff(day="2026-11-30")), repo(cff(day="2026-12-02"))],
            "date": [repo(cff(day="2026-11-29")), repo(cff(day="2025-12-01"))],
            "wrong": [repo(cff("1.2.2")), repo(cff("11.2.3")), repo(cff("1.2.3"), tag="v1.2.3-rc.1"),
                      repo(cff(None)), repo(cff(day=None)), repo(cff(day="soon")),
                      repo(cff() + 'version: "1.2.3"\n'), repo(cff("demo"), tag="demo"),
                      repo(cff(), tag="latest"), repo(cff(), tag=None, tags=0)],
            "missing": [repo()],
            "unreleased": [repo(cff(None), tag="latest"), repo(cff(None), tag=None, tags=0)],
        }
        for state, repos in cases.items():
            for index, one in enumerate(repos):
                with self.subTest(state=state, index=index):
                    self.assertEqual(fleet.judge(one)[0], state)


class Run(unittest.TestCase):
    def status(self, result, tagged=None):
        second = subprocess.CompletedProcess([], 0, stderr="", stdout=json.dumps(
            {"data": {"r0": {"object": {"text": tagged} if tagged else None}}}))
        with mock.patch.object(fleet.subprocess, "run", side_effect=[result, second]), mock.patch("builtins.print"):
            return fleet.main(["owner"])

    def test_exit_status(self):
        self.assertEqual(self.status(answer([repo(cff())])), 0)
        self.assertEqual(self.status(answer([repo(cff("1.2.2"))])), 1)
        self.assertEqual(self.status(answer([repo(cff())]), tagged=cff("1.2.2")), 0)
        self.assertEqual(self.status(answer([repo(cff(day="2026-11-29"))])), 1)
        self.assertEqual(self.status(answer([repo(cff())], total=2)), 2)
        self.assertEqual(self.status(answer([], code=1)), 2)


if __name__ == "__main__":
    unittest.main()
