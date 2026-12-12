#!/usr/bin/env python3
"""Compare CITATION.cff with the latest release in every public repository of an owner.

Read only: it runs GraphQL queries through gh and prints a report.

    python3 citation_fleet.py OWNER          the report
    python3 citation_fleet.py OWNER --json   the same, as JSON

Exit status: 0 nothing to correct, 1 something to correct, 2 the check could not run.
"""

import datetime
import json
import re
import subprocess
import sys

QUERY = """
query($owner: String!, $after: String) {
  repositoryOwner(login: $owner) {
    repositories(first: 50, after: $after, privacy: PUBLIC, ownerAffiliations: OWNER,
                 orderBy: {field: STARGAZERS, direction: DESC}) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        name isFork isArchived isEmpty stargazerCount
        latestRelease { tagName publishedAt }
        releases(first: 1) { totalCount }
        refs(refPrefix: "refs/tags/", first: 1) { totalCount }
        object(expression: "HEAD:CITATION.cff") { ... on Blob { text } }
      }
    }
  }
}
"""


def graphql(query, **variables):
    command = ["gh", "api", "graphql", "-f", f"query={query}"]
    for name, value in variables.items():
        command += ["-f", f"{name}={value}"]
    answer = subprocess.run(command, capture_output=True, text=True, check=False)
    if answer.returncode:
        raise RuntimeError(answer.stderr.strip())
    return json.loads(answer.stdout)["data"]


def add_tagged(owner, repos):
    """Give each released repository the CITATION.cff of its tag, or None."""
    released = [repo for repo in repos if repo["latestRelease"]]
    for start in range(0, len(released), 40):
        batch = released[start:start + 40]
        parts = []
        for index, repo in enumerate(batch):
            path = json.dumps(f"refs/tags/{repo['latestRelease']['tagName']}:CITATION.cff")
            parts.append(f"r{index}: repository(owner: $owner, name: {json.dumps(repo['name'])}) "
                         f"{{ object(expression: {path}) {{ ... on Blob {{ text }} }} }}")
        found = graphql("query($owner: String!) {" + "\n".join(parts) + "}", owner=owner)
        for index, repo in enumerate(batch):
            repo["tagged"] = found[f"r{index}"]["object"]


def repositories(owner):
    """Every public repository, or an error: a partial list would read as a clean one."""
    nodes, after = [], None
    while True:
        found = graphql(QUERY, owner=owner, **({"after": after} if after else {}))["repositoryOwner"]
        if not found:
            raise RuntimeError(f"no owner named {owner}")
        page = found["repositories"]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    if len(nodes) != page["totalCount"]:
        raise RuntimeError(f"read {len(nodes)} repositories of {page['totalCount']}")
    return nodes


def field(text, name):
    found = re.findall(rf"^{name}:[ \t]*(.*?)[ \t]*(?:#.*)?$", text, re.MULTILINE)
    return found[0].strip("\"'") if len(found) == 1 else None


def number(version):
    """1.2.3 from v1.2.3, name-v1.2.3 or 1.2.3; the text itself if it holds no such number."""
    found = re.search(r"\d+(?:\.\d+)+(?:[-+.]?[0-9A-Za-z.]+)?$", version)
    return found[0] if found else version


def judge(repo):
    """(state, detail) for one repository."""
    blob, release = repo["object"], repo["latestRelease"]
    if not blob:
        return "missing", "no CITATION.cff"
    version, day = field(blob["text"], "version"), field(blob["text"], "date-released")
    if version and not re.search(r"\d", version):
        return "wrong", f"cites {version}, which is not a version"
    if not release:
        if version and not repo["refs"]["totalCount"]:
            return "wrong", f"cites {version}, and no tag exists"
        return "unreleased", f"cites {version or 'no version'}, {repo['refs']['totalCount']} tags"
    if not version and not re.search(r"\d", release["tagName"]):
        return "unreleased", f"the latest release, {release['tagName']}, has no number"
    if not version:
        return "wrong", f"no version, the latest release is {release['tagName']}"
    if number(version) != number(release["tagName"]):
        return "wrong", f"cites {version}, the latest release is {release['tagName']}"
    if not day:
        return "wrong", f"{version} without date-released"
    published = datetime.date.fromisoformat(release["publishedAt"][:10])
    try:
        days = abs((datetime.date.fromisoformat(day) - published).days)
    except ValueError:
        return "wrong", f"date-released is {day}"
    if days:
        return ("near" if days == 1 else "date"), f"{version} on {day}, published on {published}"
    if repo["tagged"]:
        cited = field(repo["tagged"]["text"], "version")
        if not cited or number(cited) != number(release["tagName"]):
            return "tagged", f"the tree of {release['tagName']} cites {cited or 'no version'}"
        return "proven", f"{version} on {day}"
    return "ok", f"{version} on {day}"


TITLES = {
    "wrong": "Another version than the latest release, or an unreadable field",
    "date": "Right version, a day more than one away from the publication",
    "near": "Right version, one day away (release prepared the day before, or time zone)",
    "missing": "No CITATION.cff",
    "unreleased": "CITATION.cff, but no numbered release to compare with",
    "tagged": "Right now, but the tagged tree cites another version (the next release clears it)",
    "proven": "Version and day match, and the tagged tree cites its own tag",
    "ok": "Version and day match; the release is older than its CITATION.cff",
}


def main(arguments):
    if not arguments or arguments[1:] not in ([], ["--json"]):
        print("usage: citation_fleet.py OWNER [--json]", file=sys.stderr)
        return 2
    try:
        found = repositories(arguments[0])
        own = [r for r in found if not (r["isFork"] or r["isArchived"] or r["isEmpty"])]
        add_tagged(arguments[0], own)
    except (RuntimeError, KeyError, TypeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    rows = [(*judge(r), r["name"], r["stargazerCount"], r["releases"]["totalCount"]) for r in own]
    if arguments[1:]:
        keys = ("state", "detail", "name", "stars", "releases")
        print(json.dumps([dict(zip(keys, row, strict=True)) for row in rows], indent=1))
    else:
        print(f"{len(found)} public repositories, {len(own)} checked (forks, archived and empty ones left out)")
        for state, title in TITLES.items():
            group = [row for row in rows if row[0] == state]
            print(f"\n{title}: {len(group)}")
            for _, detail, name, stars, releases in group:
                print(f"  {name} ({stars} stars, {releases} releases): {detail}")
    # "tagged" is reported and is not an error: main is already right, and a
    # published tag does not move, so only the next release can clear it.
    return int(any(row[0] in ("wrong", "date") for row in rows))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
