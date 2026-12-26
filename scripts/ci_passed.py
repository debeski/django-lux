"""Did CI pass on exactly the code of this commit already? Prints ``tested=true`` or ``tested=false``.

The release workflow asks before it runs the package's tests. A release tag sits on the
merge commit of a pull request, and that pull request ran the same tests a few minutes
earlier. They need not run again when

- the merge changed nothing: the merge commit holds the very tree of the pull request's head;
- the head is a branch of this repository, not of a fork;
- a CI run of that head for the pull request succeeded; and
- it is recent, because a run installs the newest versions of what DjangoLux depends on.

Every other case, an unanswered question included, is ``tested=false``: the tests run.
"""

import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

WORKFLOW = 'ci.yml'
MAX_AGE = timedelta(days=2)


def tested_run(repository, commit, tree, ask, now):
    """``(run, None)`` for the CI run that tested ``tree``, else ``(None, why not)``.

    ``ask(path)`` answers a GitHub API path under the repository.
    """
    for pull in ask(f'commits/{commit}/pulls'):
        head = pull['head']
        if pull.get('merge_commit_sha') != commit or not pull.get('merged_at'):
            continue
        if (head.get('repo') or {}).get('full_name') != repository:
            return None, f"pull request {pull['number']} comes from another repository"
        if ask(f"git/commits/{head['sha']}")['tree']['sha'] != tree:
            return None, f"the merge of pull request {pull['number']} changed the code it was tested with"
        runs = ask(f"actions/workflows/{WORKFLOW}/runs?head_sha={head['sha']}&event=pull_request&per_page=20")['workflow_runs']
        for run in runs:
            if run['head_sha'] != head['sha'] or run['status'] != 'completed' or run['conclusion'] != 'success':
                continue
            age = now - datetime.fromisoformat(run['updated_at'].replace('Z', '+00:00'))
            if age <= MAX_AGE:
                return run, None
            return None, f"the CI run of pull request {pull['number']} is {age.days} days old"
        return None, f"pull request {pull['number']} has no CI run that passed"
    return None, 'the commit is not the merge of a pull request'


def _git(*args):
    return subprocess.run(['git', *args], check=True, capture_output=True, text=True).stdout.strip()


def main():
    repository = os.environ['GITHUB_REPOSITORY']

    def ask(path):
        request = urllib.request.Request(
            f'https://api.github.com/repos/{repository}/{path}',
            headers={'Authorization': f"Bearer {os.environ['GH_TOKEN']}", 'Accept': 'application/vnd.github+json'})
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.load(answer)

    try:
        run, reason = tested_run(repository, _git('rev-parse', 'HEAD'), _git('rev-parse', 'HEAD^{tree}'), ask, datetime.now(timezone.utc))
    except Exception as exc:  # noqa: BLE001 - whatever went wrong, the tests can still run
        run, reason = None, f'GitHub gave no answer ({type(exc).__name__})'
    print(f"This code passed CI: {run['html_url']}" if run else f'The tests run: {reason}.', file=sys.stderr)
    print(f"tested={'true' if run else 'false'}")


if __name__ == '__main__':
    main()
