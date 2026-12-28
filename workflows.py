"""Render static GitHub cron expressions from config.json."""
from common import C,publish


def render(name):
    minute = C['minute']
    interval = C['publicInterval']
    if not 0 <= minute < 60 or interval < 5 or 60 % interval:
        raise ValueError("Invalid minute or interval")
    # Keep one cron per workflow; entry is permitted at actual run time.
    cron = {'collect':f"{C['collectMinute']} * * * *",
            'engine':f'{minute % interval}-59/{interval} * * * *',
            'watchdog':f"1-59/{C['watchMinutes']} * * * *"}[name]
    schedule = f"    - cron: '{cron}'"
    gate = "github.event.repository.visibility == 'public' && vars.RELAY_ENGINE_ENABLED != 'false' && github.ref_name == 'main'"
    if name=='engine':
        # A deployment of the engine workflow triggers one real validation
        # run; ordinary portfolio/data commits never match this path.
        schedule += '\n  push:\n    branches: [main]\n    paths: [".github/workflows/engine.yml"]'
    if name=='watchdog':
        # The external monitor may wake only this workflow, never the engine
        # directly. No data/state/metrics commit matches this path.
        schedule += '\n  push:\n    branches: [main]\n    paths: ["ops/heartbeat.json"]'
    permissions = 'contents: read\n  issues: write' if name=='watchdog' else 'contents: write'
    body = f"""name: relay-{name}
on:
  workflow_dispatch:
  schedule:
{schedule}
permissions:
  {permissions}
  actions: write
concurrency:
  group: crypto-market-relay
  cancel-in-progress: false
jobs:
  {name}:
    if: {gate}
    runs-on: ubuntu-latest
    timeout-minutes: {dict(collect=4,engine=4,watchdog=2)[name]}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          ref: ${{{{ github.ref_name }}}}
      - id: window
        env:
          GH_TOKEN: ${{{{ github.token }}}}
        run: |
          if python3 -c 'from engine import *; exit(int(END is None or datetime.now(UTC)<END))'; then
            echo "ended=true" >> "$GITHUB_OUTPUT"
            if [ "$GITHUB_EVENT_NAME" = schedule ] && [ "{name}" != engine ]; then
              gh workflow disable {name}.yml
            fi
          fi
"""
    if name=='watchdog':
        return body+"""      - name: Observe local collector status (read only, engine remains independent)
        if: steps.window.outputs.ended != 'true'
        continue-on-error: true
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          set -o pipefail
          if ! timeout 8s gh api repos/enerclicgroup-cyber/crypto-market-relay-public/issues/17 | python3 -c 'import json,sys,time; from collector_presence import classify; print(json.dumps(classify(json.load(sys.stdin),time.time())))'; then
            echo '{"mode":"cloud_only","reason":"presence_unverified"}'
          fi
      - run: python3 watchdog.py
        if: steps.window.outputs.ended != 'true'
        env:
          GH_TOKEN: ${{ github.token }}
"""
    if name=='collect':
        body += """      - run: python3 -m unittest && python3 relay.py && python3 scan.py
        if: steps.window.outputs.ended != 'true'
"""
    else:
        body += """      - name: Validate code
        run: python3 -m unittest -q
      - id: simulate
        continue-on-error: true
        env:
          RELAY_CRON: ${{ github.event.schedule }}
          GH_TOKEN: ${{ github.token }}
        run: python3 engine.py --scheduled
"""
    paths = 'data/latest.json data/scan.json' if name=='collect' else 'data state/portfolio.json docs'
    body += f"""      - name: Publish on current branch only
        run: |
          git config user.name github-actions
          git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
          git add {paths}
          git diff --cached --quiet && exit 0
          git commit -m "Relay {name} $GITHUB_RUN_ID"
          if ! git push origin "HEAD:refs/heads/$GITHUB_REF_NAME"; then
            # One non-forced retry if a concurrent wake-up was the only change.
            git fetch origin "$GITHUB_REF_NAME"
            git diff --name-only HEAD^ FETCH_HEAD > /tmp/relay_changed_paths
            if grep -Fxv 'ops/heartbeat.json' /tmp/relay_changed_paths; then exit 1; fi
            git rebase FETCH_HEAD
            git push origin "HEAD:refs/heads/$GITHUB_REF_NAME"
          fi
"""
    if name=='collect':
        body += """      - name: Wake engine after successful publication
        if: steps.window.outputs.ended != 'true'
        env:
          GH_TOKEN: ${{ github.token }}
        run: python3 -c 'from watchdog import wake_after_collect; wake_after_collect()'
"""
    if name=='engine':
        body += """      - if: steps.simulate.outcome == 'failure'
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          python3 -c 'from watchdog import sync; sync(["Erreur moteur ou comptabilité"])'
          exit 1
      - if: steps.window.outputs.ended == 'true' && github.event_name == 'schedule'
        env:
          GH_TOKEN: ${{ github.token }}
        run: gh workflow disable engine.yml
"""
        body = body.replace('  actions: write','  issues: write\n  actions: write')
    return body


if __name__=='__main__':
    publish({'.github/workflows/'+name+'.yml':render(name) for name in ('engine','collect','watchdog')})
