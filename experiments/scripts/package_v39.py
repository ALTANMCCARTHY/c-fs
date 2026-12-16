#!/usr/bin/env python3
"""Freeze the v0.39 multiwriter experiment and paper source packages."""
import hashlib, json, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT.parent
PAPER = MAIN / 'paper'
RESULTS = ROOT / 'results'
FORMAL = RESULTS / 'lease_nonopen_multiwriter_ablation'
EXP_ZIP = MAIN / '零配合写时协调_v0.39_实验包.zip'
PAPER_ZIP = MAIN / 'CMU工作论文_v0.39_源码图件.zip'
REPRO = RESULTS / 'v39_REPRODUCTION_MANIFEST.json'
VERSIONED_PDF = RESULTS / 'CMU工作论文_v0.39_多写者调度泛化.pdf'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null = {'CIR_A':None,'CIR_B':None,'CIR_C':None,'CIR_D':None,'delta':None,'pi':None,'pi_obs':None,'task_wall':None,'task_tail':None,'throughput':None,'tokens':None,'execution_ready':False}


def add(z, disk, arc):
    info = zipfile.ZipInfo(arc, date_time=(2026,12,8,0,0,0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    z.writestr(info, Path(disk).read_bytes())


def main():
    paper_audit = json.loads((PAPER/'.preview/v39_audit.json').read_text())
    visual = json.loads((PAPER/'.preview/v39_visual_review.json').read_text())
    manifest_audit = json.loads((FORMAL/'MANIFEST_AUDIT.json').read_text())
    assert paper_audit['passed']==paper_audit['total']==41 and paper_audit['pages']==59
    assert visual['status']=='passed' and visual['pdf_sha256']==paper_audit['pdf_sha256']
    assert manifest_audit['passed'] and all(x['pass'] for x in manifest_audit['checks'])
    repro = {
      'schema':'cmu-cfs-v39-reproduction-manifest','version':'0.39','seed':2026120826,
      'evidence_tier':'mechanism_real_writer_multiwriter','real_agent':agent_null,
      'formal':{'directory':'results/lease_nonopen_multiwriter_ablation','records':480,'writer_attempts':2640,'internal_checks':2407,'independent_checks':24,'policy_checks':7,'artifact_members':17520,'manifest_members':17527,
        'raw_sha256':sha(FORMAL/'runs.jsonl'),'validation_sha256':sha(FORMAL/'validation.json'),'audit_sha256':sha(FORMAL/'audit.json'),'policy_sha256':sha(FORMAL/'POLICY_ANALYSIS.json'),'preregistration_sha256':sha(FORMAL/'PREREGISTRATION.json')},
      'regression':{'specialized_tests':13,'full_suite_tests':263,'seconds':150.760,'full_suite_log':'campaign/logs/full-suite-46.log','full_suite_sha256':sha(ROOT/'campaign/logs/full-suite-46.log'),'failed_harness_log':'campaign/logs/full-suite-45.log','failed_harness_sha256':sha(ROOT/'campaign/logs/full-suite-45.log')},
      'development':[{'directory':'results/lease_nonopen_multiwriter_ablation_dev_01','checks':'103/107','raw_sha256':sha(RESULTS/'lease_nonopen_multiwriter_ablation_dev_01/runs.jsonl')},{'directory':'results/lease_nonopen_multiwriter_ablation_dev_02','checks':'107/107','raw_sha256':sha(RESULTS/'lease_nonopen_multiwriter_ablation_dev_02/runs.jsonl')}],
      'paper':{'pages':59,'pdf_sha256':sha(PAPER/'main.pdf'),'tex_sha256':sha(PAPER/'main.tex'),'machine_audit':'41/41','visual_pages':visual['pages_reviewed'],'visual_status':visual['status']},
      'commands':['python3 pipeline/lease_nonopen_multiwriter_ablation.py','python3 pipeline/lease_nonopen_multiwriter_ablation_audit.py','python3 pipeline/lease_nonopen_multiwriter_policy_analysis.py','python3 -m unittest discover -s tests -v','cd ../paper && pdflatex -interaction=nonstopmode -halt-on-error main.tex'],
      'outputs':[EXP_ZIP.name,PAPER_ZIP.name],
      'prohibitions':['Do not interpret ablated commits as correct normal-policy admissions.','Do not count skipped no-retry recovery as a writer attempt.','Do not treat no-AST empty traces as missing evidence.','Do not replace missing real-agent outcomes with mechanism, surrogate, adapter, replay or reference data.']
    }
    REPRO.write_text(json.dumps(repro,ensure_ascii=False,indent=2)+'\n')
    files=[]
    for dirname in ['src','scripts','tests','figures','pipeline']:
        files += sorted(p for p in (ROOT/dirname).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc')
    files += sorted(p for p in (ROOT/'agents/protocol').rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc')
    files += sorted(p for p in (ROOT/'campaign/logs').glob('*') if p.is_file())
    files += sorted(p for p in RESULTS.rglob('*') if p.is_file() and p.suffix!='.zip')
    for p in [ROOT/'provenance/SOURCE_REGISTRY.json',PAPER/'.preview/v39_audit.json',PAPER/'.preview/v39_visual_review.json',VERSIONED_PDF]:
        if p.is_file(): files.append(p)
    files=sorted(set(files),key=lambda p:p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else str(p))
    with zipfile.ZipFile(EXP_ZIP,'w',allowZip64=True) as z:
        for p in files:
            arc=p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else ('paper_verification/'+p.name if p.parent==PAPER/'.preview' else p.name)
            add(z,p,arc)
        info=zipfile.ZipInfo('README_v39.txt',date_time=(2026,12,8,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
        z.writestr(info,'v0.39 mechanism-only multiwriter package. Formal data are under results/lease_nonopen_multiwriter_ablation. Development failures and the failed full-suite harness invocation are preserved. Real-agent result cells remain empty.\n')
    paper_files=[]
    for pattern in ['*.tex','*.bib','*.sty']:
        paper_files += sorted(PAPER.glob(pattern))
    paper_files += sorted(p for p in (PAPER/'figures').glob('*') if p.is_file())
    paper_files += [PAPER/'audit_v39.py',PAPER/'.preview/v39_audit.json',PAPER/'.preview/v39_visual_review.json',VERSIONED_PDF]
    with zipfile.ZipFile(PAPER_ZIP,'w',allowZip64=True) as z:
        for p in sorted(set(paper_files),key=str):
            arc=p.name if p.parent in {PAPER,RESULTS} else ('figures/'+p.name if p.parent==PAPER/'figures' else 'verification/'+p.name)
            add(z,p,arc)
        info=zipfile.ZipInfo('README_v39.txt',date_time=(2026,12,8,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
        z.writestr(info,'Compile with pdflatex twice in the package root. PDF: CMU工作论文_v0.39_多写者调度泛化.pdf. Machine audit 41/41; targeted visual review passed on 10 pages. Real-agent cells remain empty.\n')
    print(json.dumps({'experiment_zip':str(EXP_ZIP),'experiment_members':len(zipfile.ZipFile(EXP_ZIP).namelist()),'experiment_bytes':EXP_ZIP.stat().st_size,'experiment_sha256':sha(EXP_ZIP),'paper_zip':str(PAPER_ZIP),'paper_members':len(zipfile.ZipFile(PAPER_ZIP).namelist()),'paper_bytes':PAPER_ZIP.stat().st_size,'paper_sha256':sha(PAPER_ZIP),'reproduction_manifest_sha256':sha(REPRO)},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
