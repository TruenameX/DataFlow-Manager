"""macOS process-group experiment; not proof of a stalled kernel spawn.

The launcher has created a child but has not returned its PID to the owner.
The child publishes identity through an independent observation pipe. The
owner terminates and reaps the launcher before killing the anchored group.
Run directly; this fixture opens no network sockets and retains no credentials.
"""

import os
import select
import signal
import subprocess
import sys
import time


def existing_child():
    started = time.monotonic()
    anchor = launcher = None
    read_fd = write_fd = None
    try:
        read_fd, write_fd = os.pipe()
        anchor = subprocess.Popen(
            [sys.executable, "-B", "-c", "import time; time.sleep(30)"],
            process_group=0, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pgid = os.getpgid(anchor.pid)
        child_code = (
            'import os,sys,time; fd=int(sys.argv[1]); '
            'os.write(fd,(str(os.getpid())+" "+str(os.getpgrp())+"\\n").encode()); '
            'time.sleep(30)'
        )
        launcher_code = (
            'import subprocess,sys,time; fd=int(sys.argv[1]); '
            'subprocess.Popen([sys.executable,"-B","-c",sys.argv[2],str(fd)],'
            'pass_fds=(fd,),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,'
            'stderr=subprocess.DEVNULL); time.sleep(30)'
        )
        launcher = subprocess.Popen(
            [sys.executable, "-B", "-c", launcher_code, str(write_fd), child_code],
            process_group=pgid, pass_fds=(write_fd,), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        os.close(write_fd)
        write_fd = None
        if not select.select([read_fd], [], [], 3)[0]:
            raise RuntimeError("child did not report identity")
        child_pid, child_group = map(int, os.read(read_fd, 128).split())
        if child_group != pgid:
            raise RuntimeError("child did not inherit the anchored process group")
        launcher.terminate()
        launcher.wait(timeout=3)
        os.killpg(pgid, signal.SIGKILL)
        anchor.wait(timeout=3)
        deadline = time.monotonic() + 3
        while True:
            try:
                os.kill(child_pid, 0)
            except ProcessLookupError:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("child PID still exists")
            time.sleep(0.02)
        if not select.select([read_fd], [], [], 1)[0] or os.read(read_fd, 1) != b"":
            raise RuntimeError("observation pipe still open")
        print(f"existing child: group inherited; launcher and anchor reaped; child PID absent; "
              f"pipe EOF; elapsed={time.monotonic() - started:.3f}s")
        print("limits: child already existed; no stuck kernel spawn or direct reap of orphan")
    finally:
        if launcher is not None and launcher.poll() is None:
            launcher.kill()
            launcher.wait()
        if anchor is not None and anchor.poll() is None:
            try:
                os.killpg(os.getpgid(anchor.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            anchor.wait()
        if write_fd is not None:
            os.close(write_fd)
        if read_fd is not None:
            os.close(read_fd)


def delayed_launch_wrapper():
    """Kill a launcher before its Python-delayed child creation, not in a syscall."""
    started = time.monotonic()
    anchor = launcher = None
    read_fd = write_fd = None
    try:
        read_fd, write_fd = os.pipe()
        anchor = subprocess.Popen(
            [sys.executable, "-B", "-c", "import time; time.sleep(30)"],
            process_group=0, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pgid = os.getpgid(anchor.pid)
        child_code = 'import os,sys,time; os.write(int(sys.argv[1]),b"late\\n"); time.sleep(30)'
        launcher_code = (
            'import subprocess,sys,time; print("waiting",flush=True); time.sleep(0.4); '
            'subprocess.Popen([sys.executable,"-B","-c",sys.argv[2],sys.argv[1]],'
            'pass_fds=(int(sys.argv[1]),),stdin=subprocess.DEVNULL,'
            'stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)'
        )
        launcher = subprocess.Popen(
            [sys.executable, "-B", "-c", launcher_code, str(write_fd), child_code],
            process_group=pgid, pass_fds=(write_fd,), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        os.close(write_fd)
        write_fd = None
        if not select.select([launcher.stdout], [], [], 3)[0] or launcher.stdout.readline() != b"waiting\n":
            raise RuntimeError("launcher did not reach controlled delay")
        launcher.terminate()
        launcher.wait(timeout=3)
        os.killpg(pgid, signal.SIGKILL)
        anchor.wait(timeout=3)
        # Wait past the planned child creation time; EOF proves every holder
        # of this observation pipe closed, without treating it as kernel proof.
        time.sleep(0.5)
        if not select.select([read_fd], [], [], 1)[0] or os.read(read_fd, 16) != b"":
            raise RuntimeError("late child or open observation pipe")
        print(f"Python-delayed spawn: no late child observed; pipe EOF; "
              f"launcher and anchor reaped; elapsed={time.monotonic() - started:.3f}s")
        print("limits: launcher stopped before spawn syscall, not during a system spawn")
    finally:
        if launcher is not None:
            if launcher.poll() is None:
                launcher.kill()
                launcher.wait()
            if launcher.stdout is not None:
                launcher.stdout.close()
        if anchor is not None and anchor.poll() is None:
            try:
                os.killpg(os.getpgid(anchor.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            anchor.wait()
        if write_fd is not None:
            os.close(write_fd)
        if read_fd is not None:
            os.close(read_fd)


if __name__ == "__main__":
    existing_child()
    delayed_launch_wrapper()
