"""Pure recovery-layout reconciliation; no authorization or filesystem writes.

A journal phase can lag a durable rename. Derive the next recovery action
from verified directory identities and the actual selected revision instead.
Any unknown or contradictory layout requires operator review.
"""
def recovery_action(selected,source,target,live,prior,failed):
    if source==target or selected not in (source,target):
        raise PermissionError("unexpected selected revision")
    if live not in ("source","target","absent") or prior not in ("source","absent") or failed not in ("target","absent"):
        raise PermissionError("unknown recovery tree identity")
    if prior=="source":
        if live=="target" and failed=="absent":
            return "retain_target_then_restore"
        if live=="absent":
            if selected==target and failed!="target":
                raise PermissionError("selected target missing without retained evidence")
            return "restore_prior"
        raise PermissionError("contradictory retained source layout")
    if live=="source":
        if selected==target and failed!="target":
            raise PermissionError("selected target missing without retained evidence")
        return "source_already_restored"
    raise PermissionError("verified retained source unavailable")
