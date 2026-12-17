"""Offline, non-mutating release transition plan. Does not authorize deployment."""
from pathlib import Path
from gold_release_registry import hex_value,sha
from gold_release_switch import render,release_name,stopped
from gold_runtime_gate import digest

def plan(*,root,prior_commit,prior_manifest,candidate_commit,candidate_manifest,
         direction,observed_unit,observed_selector,observed_gate,expected_gate_digest):
    """Compute exact selector/gate expectations, never apply them.

    Operational approval, trusted inventory verification, held locks, fresh
    broker flat evidence and durable checkpoint must be obtained by the host.
    """
    for value,n in ((prior_commit,40),(prior_manifest,64),(candidate_commit,40),
                    (candidate_manifest,64),(expected_gate_digest,64)):
        hex_value(value,n)
    if prior_commit==candidate_commit or direction not in ("deploy","rollback"):
        raise ValueError("distinct releases and exact direction required")
    old=(prior_commit,prior_manifest);new=(candidate_commit,candidate_manifest)
    if direction=="rollback":old,new=new,old
    root=Path(root)
    old_name=release_name(old[0]);new_name=release_name(new[0])
    if not stopped(observed_unit) or observed_unit.get("WorkingDirectory")!=str(root/old_name):
        raise PermissionError("exact stopped source required")
    if observed_selector!=render(root,old_name,*old):
        raise PermissionError("selector source mismatch")
    if type(observed_gate) is not dict or set(observed_gate)!={"version","symbol","environment","commit_sha","manifest_sha256","generation","paused"}:
        raise ValueError("gate schema")
    if (type(observed_gate["version"]) is not int or observed_gate["version"]!=1
        or observed_gate["symbol"]!="XAUTUSD" or observed_gate["environment"]!="demo"
        or observed_gate["commit_sha"]!=old[0] or observed_gate["manifest_sha256"]!=old[1]
        or observed_gate["paused"] is not True
        or type(observed_gate["generation"]) is not int
        or not 0<=observed_gate["generation"]<2**63-2
        or digest(observed_gate)!=expected_gate_digest):
        raise PermissionError("exact paused source gate required")
    target_gate=dict(observed_gate,commit_sha=new[0],manifest_sha256=new[1],
                     generation=observed_gate["generation"]+1,paused=True)
    target_selector=render(root,new_name,*new)
    return dict(status="offline_plan_only",direction=direction,source_release=old_name,
        target_release=new_name,source_selector_sha256=sha(observed_selector),
        target_selector_sha256=sha(target_selector),target_selector=target_selector,
        source_gate_sha256=expected_gate_digest,target_gate=target_gate,
        target_gate_sha256=digest(target_gate),deployment_authorized=False,
        execution_effect="none")

def verified_v23_predecessor(policy,*,root,registry_root,trust,directory):
    """Verify the signed, registered immediate predecessor independently.

    The candidate's signed policy is verified by its registry before this
    function is used. Recheck the old envelope and both installed source
    inventories; do not use the old Admin release as active authority.
    """
    import vm_release
    import consolidated_package as package
    from gold_package_binding import bound_policy
    from gold_release_registry import validate_v23_policy,verify_v23_package,bounded,decode
    p=validate_v23_policy(policy,policy['commit'],policy['manifest_sha256'])
    q=p['predecessor']
    bundle=vm_release.CONSOLIDATED_CANDIDATES/q['admin_commit']
    for name in (*package.ARTIFACTS,package.ENVELOPE,package.SIGNATURE):
        trust(bundle/name)
    key=bounded(vm_release.KEYS/'release.pub',8192,trust)
    report,prior=bound_policy(bundle,q['admin_commit'],q['sequence'],public_key=key)
    if (report.get('signature_verified') is not True or
            report.get('manifest_sha256')!=q['admin_manifest_sha256']):
        raise PermissionError('previous Admin envelope unverified')
    validate_v23_policy(prior,q['commit'],q['manifest_sha256'])
    for name in ('base_release','base_composite_commit','base_manifest_sha256',
                 'configuration_sha256','operating_configuration'):
        if prior[name]!=p[name]:raise PermissionError('predecessor configuration or integrity base differs')
    root=Path(root)
    base=directory(root/p['base_release'])
    source=directory(root/release_name(q['commit']))
    target=directory(root/release_name(p['commit']))
    record=decode(bounded(Path(registry_root)/'gold-release-registry'/(q['commit']+'.json'),4096,trust))
    if record!={k:prior[k] for k in ('commit','manifest_sha256','base_manifest_sha256')}:
        raise PermissionError('previous Gold registration unverified')
    verify_v23_package(base,source,prior,trust=trust)
    verify_v23_package(base,target,p,trust=trust)
    verify_v23_storage(source,target,p,trust=trust)
    return prior


def verify_v23_storage(source,target,policy,*,trust):
    """Run only after both complete inventories and predecessor proof pass.

    Keep byte equality for ordinary transitions. Like verify_journal_classes,
    bind the reviewed storage change to both exact inventories. Never accept
    another patch on the strength of a matching schema alone.
    """
    from gold_release_registry import bounded
    reviewed=policy['commit']=='7371e0b2b916e89dcee798f564cda7425cc99cae'
    pins={
        'demo_execution.py':(
            'a84dfae70700bf0dfa07ebef71fb2d47a3f5d7e66645ca78705cee67475ec3aa',
            '64de06eb38f5015df36fa27e9f425f4eb7bdbb7a587601b9bf84a1b6331ffcef'),
        'execution_contract.py':(
            'ead7f491157c8b2a2108e8d3fce44a288250eed12cede391871b5af9e5dbb504',
            '4a65deda75c628129543cb2701be8c0f83a0bfd1cfe0f9653d99eca97a75d64a'),
        'live_tape.py':(
            '5eb23bb536116b642467d1754b66e8ac752e619d6f0e898a2976c6ceea943a9d',
            '453e8a07ca3390c006a4f39e5771ad7dfa47bd5bb7f17a730962a4449f814f87'),
    }
    if reviewed:
        expected=dict(commit='8dba959092757c91bb559074d7610131d553ebad',
            manifest_sha256='056877831aaa793a9b782a98927fc0f9ac3fbfe10c9bdb2e51d5e97ae1cb00e8',
            admin_commit='41a7e4f8fd57a4086e3f42fecd05e93e3edd5afd',
            admin_manifest_sha256='a7586bd379d44d14d726847081320e3375bde9bf9ad8ddbbbe4804ff1ae7786b',
            sequence=1797367527)
        if (policy.get('predecessor')!=expected or policy['version']!=4
                or policy['environment']!='demo' or policy['symbol']!='XAUTUSD'
                or policy['manifest_sha256']!='013c91c59d96639080ba2c7ff5a654ece18dd0f7a2794966787541ee8d9b0742'
                or policy['configuration_sha256']!='8af0b7766e188128553668b85ee1605fda238b4a7a8440e4b901ba96855dc309'):
            raise PermissionError('unreviewed V1.0.4 storage transition')
    for name in ('demo_execution.py','execution_contract.py','strategy_control.py','live_tape.py'):
        rel='research/gold_v23/'+name
        before=bounded(source/rel,2097152,trust)
        after=bounded(target/rel,2097152,trust)
        if reviewed and name in pins:
            if (sha(before),sha(after))!=pins[name]:
                raise PermissionError('unreviewed storage pair: '+name)
        elif before!=after:
            raise PermissionError('V2.3 persistent storage code differs: '+name)


def verify_pair(*,root,policy,report,trust,directory):
    """Read-only verification of both installed release inventories.

    The report must come from the existing signature-verifying registry.
    This does not grant operational authority or alter either release.
    """
    from gold_release_registry import validate_policy,verify_amendment_package,bounded
    p=validate_policy(policy,policy["commit"],policy["manifest_sha256"])
    if p["version"] not in (3,4):raise ValueError("amendment policy required")
    expected=dict(symbol="XAUTUSD",environment="demo",commit_sha=p["commit"],
        manifest_sha256=p["manifest_sha256"],base_manifest_sha256=p["base_manifest_sha256"],
        integrity_verified=True,signature_verified=True,registered=True,
        deployment_authorized=False,execution_effect="none")
    if type(report) is not dict or any(type(report.get(k)) is not type(v) or report[k]!=v for k,v in expected.items()):
        raise PermissionError("signed registered exact amendment required")
    root=Path(root)
    base=directory(root/p["base_release"])
    candidate=directory(root/release_name(p["commit"]))
    raw,nold,nnew=verify_amendment_package(base,candidate,p,trust=trust)
    verify_journal_classes(*(bounded(location/"recover_trading/gold_v2_episode.py",2097152,trust)
                             for location in (base,candidate)),policy=p)
    return dict(status="offline_pair_verified",baseline_files=nold,candidate_files=nnew,
        base_manifest_sha256=p["base_manifest_sha256"],candidate_manifest_sha256=sha(raw),
        prior_release=p["base_release"],candidate_release=release_name(p["commit"]),
        journal_compatible=True,deployment_authorized=False,execution_effect="none")


def verify_journal_classes(prior,candidate,*,policy):
    """Permit only identical classes or the exact reviewed additive warning pair.

    Full signed release inventories are verified by verify_pair before this
    check. The pinned pair preserves schema, reserve/conflict guards and SQL
    writes; it adds the reviewed diagnostic terminal state, never verified P&L.
    Class source hashes avoid Python-version-specific AST serialization pins.
    """
    import ast
    from gold_release_registry import COMBINED_REVIEW_POLICY
    classes=[];hashes=[]
    for raw in (prior,candidate):
        source=raw.decode('utf-8');tree=ast.parse(source)
        nodes=[n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='EpisodeJournal']
        if len(nodes)!=1:raise ValueError('exact episode journal class required')
        node=nodes[0];classes.append(ast.dump(node,include_attributes=False))
        hashes.append(sha('\n'.join(source.splitlines()[node.lineno-1:node.end_lineno]).encode()))
    if classes[0]==classes[1]:return
    reviewed=('eb9f98ec705354a6486087cb53cc5fdb725f76fcbf9783f0b03f9f8083facbcc',
              'd0609854ef9ec9edbf3c932fa4c365ce67e5bafd9ec27941d5beaed22772479a')
    if policy!=COMBINED_REVIEW_POLICY or tuple(hashes)!=reviewed:
        raise PermissionError('journal compatibility unverified')
