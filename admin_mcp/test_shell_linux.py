"""Real Linux process/output tests; no trading VM or broker access."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from shell_binding import open_cwd,verify_cwd
from shell_job_runner import collect
from shell_redaction import OutputFilter


@unittest.skipUnless(sys.platform=='linux','Linux process and fd semantics required')
class LinuxShellTests(unittest.TestCase):
    def execute(self,script,limit=65536):
        with tempfile.TemporaryDirectory() as directory:
            paths={name:Path(directory)/name for name in ('stdout','stderr')}
            outputs={name:path.open('wb',buffering=0) for name,path in paths.items()}
            try:
                process=subprocess.Popen(['/bin/bash','--noprofile','--norc','-c',script],
                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                    env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':'/nonexistent'})
                code=collect(process,outputs,{name:OutputFilter(['test-secret-value']) for name in paths},limit)
            finally:
                for stream in outputs.values():stream.close()
            return code,{name:path.read_bytes() for name,path in paths.items()}

    def test_actual_multiline_stdout_stderr_and_nonzero_exit(self):
        code,output=self.execute('printf "normal\\n"\nprintf "diagnostic\\n" >&2\nexit 7\n')
        self.assertEqual(code,7)
        self.assertEqual(output,dict(stdout=b'normal\n',stderr=b'diagnostic\n'))

    def test_real_process_credentials_filtered_before_storage(self):
        code,output=self.execute('printf "test-secret-value\\napi_key=private\\n"; printf "password=private\\n" >&2')
        self.assertEqual(code,0)
        self.assertNotIn(b'private',b''.join(output.values()))
        self.assertNotIn(b'test-secret-value',b''.join(output.values()))

    def test_full_pipes_drain_after_storage_cap(self):
        code,output=self.execute('for i in {1..10000}; do printf "abcdef\\n"; printf "stderr\\n" >&2; done',100)
        self.assertEqual(code,0)
        self.assertEqual({name:len(data) for name,data in output.items()},dict(stdout=100,stderr=100))

    def test_cwd_inode_change_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory);(path/'original').mkdir();(path/'other').mkdir()
            fd=open_cwd(str(path/'original'))
            try:
                info=os.fstat(fd)
                binding=dict(cwd=dict(device=info.st_dev,inode=info.st_ino))
                verify_cwd(binding,fd)
                other=open_cwd(str(path/'other'))
                try:
                    with self.assertRaises(PermissionError):verify_cwd(binding,other)
                finally:os.close(other)
                (path/'link').symlink_to(path/'original',target_is_directory=True)
                with self.assertRaises(OSError):open_cwd(str(path/'link'))
            finally:os.close(fd)


if __name__=='__main__':unittest.main()
