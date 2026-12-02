"""Shell MCP surface; only a trusted startup-injected controller grants access."""
import re
from shell_spec import validate

TOOL_NAMES=('shell_prepare','shell_execute','shell_status','shell_output','shell_cancel','shell_history','shell_capabilities')


def register(server, manager):
    def shell_prepare(script:str,cwd:str,identity:str='user',timeout_seconds:int=300,output_limit_bytes:int=65536):
        """Prepare exact Bash bytes under the configured owner authorization. No execution occurs.

        identity is user or root. Never put credentials in a script. Bash syntax
        is unrestricted. Authenticated connector mode has no per-command approval prompt.
        """
        if type(timeout_seconds) is not int or type(output_limit_bytes) is not int:
            raise ValueError('integer shell resource limits required')
        args=validate('shell_run',dict(script=script,cwd=cwd,identity=identity,
                     timeout_seconds=str(timeout_seconds),output_limit_bytes=str(output_limit_bytes)))
        return manager.request('shell_run',args)

    def shell_execute(request_id:str,fingerprint:str):
        """Execute an exact authorized shell launch or cancellation once. Dispatch is asynchronous."""
        if any(type(v) is not str or not re.fullmatch(r'[0-9a-f]{64}',v) for v in (request_id,fingerprint)):
            raise ValueError('exact shell approval binding required')
        # A dedicated method checks operation type before consuming any claim.
        return manager.execute_shell(request_id,fingerprint)

    def shell_status(job_id:str):
        """Read the durable shell job receipt and exit status without executing anything."""
        validate('shell_cancel',dict(job_id=job_id))
        return manager.inspect('shell_status',dict(job_id=job_id))

    def shell_output(job_id:str,stream:str='stdout',offset:int=0,limit:int=2048):
        """Read bounded redacted output, base64-encoded to preserve bytes across pages."""
        validate('shell_cancel',dict(job_id=job_id))
        if stream not in ('stdout','stderr') or type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=2048:
            raise ValueError('bounded shell output page required')
        return manager.inspect('shell_output',dict(job_id=job_id,stream=stream,offset=offset,limit=limit))

    def shell_cancel(job_id:str):
        """Prepare cancellation of this exact job. Use shell_execute with the returned binding."""
        return manager.request('shell_cancel',validate('shell_cancel',dict(job_id=job_id)))

    def shell_history(before:str='',limit:int=5):
        """Read owner-scoped durable shell receipts, at most five per page."""
        if before:validate('shell_cancel',dict(job_id=before))
        if type(limit) is not int or not 1<=limit<=5:raise ValueError('bounded shell history required')
        return manager.inspect('shell_history',dict(before=before or None,limit=limit))

    def shell_capabilities():
        """Report actual provisioning, target VM, execution identities and resource limits."""
        return manager.inspect('shell_capabilities',{})

    for handler in (shell_prepare,shell_execute,shell_status,shell_output,shell_cancel,shell_history,shell_capabilities):
        server.tool()(handler)
