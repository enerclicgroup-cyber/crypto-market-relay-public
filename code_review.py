"""Deterministic, read-only PR checks; not a language model or auto-fixer."""
import argparse
import ast
import re
import subprocess
from pathlib import Path

PROTECTED = {'data/journal.jsonl','data/equity.csv','data/metrics.json','docs/RESULTS.md'}
CRITICAL = {'config.json','engine.py','scan.py','relay.py','common.py','workflows.py'}
TOKEN = re.compile(r'(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)')


def changed(base):
    # Resolve explicitly as a commit SHA, not arbitrary option or rev expression.
    if not re.fullmatch(r'[0-9a-f]{40}',base) or base=='0'*40:
        raise ValueError('base Git non verifiable')
    raw=subprocess.check_output(['git','diff','--name-status','--no-renames','-z',base,'HEAD'])
    fields=raw.decode('utf-8').split('\0')
    if fields[-1]!='' or len(fields)%2!=1:
        raise ValueError('diff Git invalide')
    return list(zip(fields[0:-1:2],fields[1:-1:2]))


def python_issues(path,source):
    out=[]
    try:
        tree=ast.parse(source,filename=path)
    except SyntaxError as exc:
        return [('erreur',path,exc.lineno or 0,'Syntaxe Python invalide; corriger avant intégration')]
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call):
            continue
        name=node.func.id if isinstance(node.func,ast.Name) else (
            node.func.attr if isinstance(node.func,ast.Attribute) else '')
        if name in ('eval','exec'):
            out.append(('erreur',path,node.lineno,'Exécution dynamique; préférer une opération explicite'))
        if any(k.arg=='shell' and isinstance(k.value,ast.Constant) and k.value.value is True
               for k in node.keywords):
            out.append(('erreur',path,node.lineno,'shell=True; préférer une liste d arguments'))
    return out


def review(entries,root=Path('.')):
    issues=[]
    root=root.resolve()
    for status,path in entries:
        # Keep portfolio/history out of code PRs; no runtime writes from this tool.
        if path.startswith('state/') or path in PROTECTED:
            issues.append(('erreur',path,0,'État ou historique dans une modification de code; retirer ce fichier du PR'))
        if path in CRITICAL or path.startswith('.github/workflows/'):
            issues.append(('attention',path,0,'Contrôle humain des règles, frais, risque, permissions et calendrier requis'))
        if status=='D':
            continue
        file=root/path
        if file.is_symlink() or not file.resolve().is_relative_to(root):
            issues.append(('erreur',path,0,'Lien ou chemin hors dépôt; utiliser un fichier ordinaire'))
            continue
        if not file.is_file():
            issues.append(('erreur',path,0,'Fichier du diff introuvable'))
            continue
        if not path.endswith(('.py','.json','.yml','.yaml','.txt','.md','.sh','.env')):
            continue
        try:
            if file.stat().st_size>5_000_000:
                raise ValueError('fichier trop volumineux')
            source=file.read_text(encoding='utf-8')
        except (OSError,ValueError,UnicodeError):
            issues.append(('erreur',path,0,'Fichier texte impossible à contrôler'))
            continue
        for line,value in enumerate(source.splitlines(),1):
            if TOKEN.search(value):
                issues.append(('erreur',path,line,'Secret potentiel; révoquer si réel et retirer du dépôt'))
        if path.endswith('.py'):
            issues.extend(python_issues(path,source))
    return issues


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--base',required=True)
    args=parser.parse_args()
    try:
        entries=changed(args.base)
        issues=review(entries)
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        print('Revue indisponible :',type(exc).__name__)
        return 1
    print(f'Revue statique : {len(entries)} fichiers; {len(issues)} remarques.')
    for level,path,line,message in issues:
        # repr neutralizes control characters in untrusted paths. Never print secrets.
        print(f'{level}: {path!r}:{line} — {message}')
    print('Contrôles limités; aucun correctif ni ordre automatique.')
    return int(any(i[0]=='erreur' for i in issues))


if __name__=='__main__':
    raise SystemExit(main())
