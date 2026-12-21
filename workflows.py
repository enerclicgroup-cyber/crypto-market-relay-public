"""Render static GitHub cron expressions from config.json."""
from common import C,publish


def render(name):
    minute = C['minute']
    interval = C['publicInterval']
    if not 0 <= minute < 60 or interval < 5 or 60 % interval:
        raise ValueError("Invalid minute or interval")
    # Keep one trigger, phase-aligned with the permitted entry minute.
    cron = {'collect':f"{C['collectMinute']} * * * *",
            'engine':f'{minute % interval}-59/{interval} * * * *',
            'watchdog':f"1-59/{C['watchMinutes']} * * * *"}[name]
    schedule = f"    - cron: '{cron}'"
    gate = "github.event.repository.visibility == 'public' && vars.RELAY_ENGINE_ENABLED != 'false'"
    if name=='engine':
        schedule += '\n  workflow_run:\n    workflows: ["relay-collect"]\n    types: [completed]\n    branches: [main]'
        gate += " && github.ref_name == 'main' && (github.event_name != 'workflow_run' || (github.event.workflow_run.conclusion == 'success' && github.event.workflow_run.head_repository.full_name == github.repository && github.event.workflow_run.head_branch == 'main'))"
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
    timeout-minutes: {dict(collect=3,engine=2,watchdog=1)[name]}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          ref: ${{{{ github.ref_name }}}}
      - id: window
        env:
          GH_TOKEN: ${{{{ github.token }}}}
        run: |
          if python3 -c 'from engine import *; exit(int(datetime.now(UTC)<END))'; then
            echo "ended=true" >> "$GITHUB_OUTPUT"
            if [ "$GITHUB_EVENT_NAME" = schedule ] && [ "{name}" != engine ]; then
              gh workflow disable {name}.yml
            fi
          fi
"""
    if name=='watchdog':
        return body+"""      - run: python3 watchdog.py
        if: steps.window.outputs.ended != 'true'
        env:
          GH_TOKEN: ${{ github.token }}
"""
    if name=='collect':
        body += """      - run: python3 -m unittest && python3 relay.py && python3 scan.py
        if: steps.window.outputs.ended != 'true'
"""
    else:
        body += """      - id: simulate
        continue-on-error: true
        env:
          RELAY_CRON: ${{ github.event.schedule }}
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
          git push origin "HEAD:refs/heads/$GITHUB_REF_NAME"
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
