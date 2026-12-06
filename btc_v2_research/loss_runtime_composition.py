"""Explicit V3.2 runtime composition. No order authorization is generated here."""
import hashlib
import time
from pathlib import Path
from btc_v2_research.demo_activation import AuthorizationProvider, AuthorizedSender, GRANT_V32, secure_document
from btc_v2_research.demo_broker_journal import BrokerJournal
from btc_v2_research.loss_execution_policy import LossExecutionPolicy
from btc_v2_research.loss_provisional_runtime import ProvisionalRuntime

BASELINE=Path("/etc/recover-btc-v3/provisional-baseline-v32.json")


def configure(engine, *, revision, transport, evidence, clock=time.time, finalized_source=None):
    """Use the existing BTC journal and sender, with a distinct V3.2 grant.

    Call before the worker starts. Neither a grant nor a baseline is minted
    by this function. The default service never calls it.
    """
    journal=engine.journal
    if journal.account!=evidence["btc_id"]:
        raise ValueError("runtime_account_mismatch")
    runtime=ProvisionalRuntime(journal,broker_history=None,clock=clock,
                               finalized_source=finalized_source)
    policy=LossExecutionPolicy(journal,settlement_ready=runtime.ready)
    provider=AuthorizationProvider(revision=revision,account=journal.account,clock=clock,
                                   grant_path=GRANT_V32,loss_execution=policy)
    history=BrokerJournal(journal,transport,evidence,clock=clock,identity_authorization=provider)
    runtime.broker_history=history
    engine.loss_execution=policy
    engine.activation_provider=provider
    engine.authorize=provider
    engine.sender=AuthorizedSender(provider)
    engine.broker_history=history
    engine.settlement_runtime=runtime
    engine.v32_revision=revision
    return runtime


def reviewed_bootstrap(engine,snapshot,*,now,baseline_path=BASELINE):
    """Explicit revision/account-bound baseline, after old worker is stopped.

    A separately reviewed root-controlled document must attest the old
    history boundary. Check that the recorded journal and new snapshot are
    flat, all fills after the reviewed boundary are absent, and the new grant
    is valid. Never reset an existing checkpoint or use an open position as
    a new starting point. Runs only within the exclusive worker cycle.
    """
    try:
        runtime=engine.settlement_runtime
        if runtime.checkpoint._checkpoint() is not None:
            return {"status":"already_initialized"}
        if not engine.activation_provider.active():
            return {"status":"withheld","reason":"v32_grant_missing"}
        doc=secure_document(baseline_path)
        expected=hashlib.sha256(engine.journal.account.encode()).hexdigest()
        if (set(doc)!={"schema","revision","account_sha256","reviewed_through_us","reviewed_flat","prior_history_reconciled"}
                or doc["schema"]!=1 or doc["revision"]!=engine.v32_revision or
                doc["account_sha256"]!=expected or doc["reviewed_flat"] is not True or
                doc["prior_history_reconciled"] is not True or
                type(doc["reviewed_through_us"]) is not int):
            return {"status":"withheld","reason":"baseline_review_invalid"}
        through=int(snapshot["captured_at"]*1_000_000)
        reviewed=doc["reviewed_through_us"]
        if (not 0<reviewed<=through or engine.journal.state("position") is not None or
                engine.journal.pending() or not runtime.checkpoint._flat(snapshot,now)):
            return {"status":"withheld","reason":"baseline_flat_unverified"}
        if runtime.broker_history.sync().get("current") is not True:
            return {"status":"withheld","reason":"baseline_broker_coverage_missing"}
        observed=engine.journal.state("broker_history")
        if (observed.get("collection_started_us",reviewed+1)>reviewed or
                runtime.checkpoint._fills(reviewed,observed["through_us"])):
            return {"status":"withheld","reason":"baseline_changed_after_review"}
        return runtime.checkpoint.bootstrap(snapshot=snapshot,now=runtime.clock(),
                          through_us=through,baseline_verified=True)
    except Exception:
        return {"status":"withheld","reason":"baseline_review_unavailable"}
