"""Recognize an explicit host refusal before Docker build/load. No retry or policy changes."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp


POLICY=Path(__file__).resolve().parents[1]/'p19-station-admission.json'


def _used(used,available):
    # The station compares the upward-rounded percentage printed by df -P.
    if used<0 or available<0 or used+available<=0:
        raise ValueError('invalid station storage counters')
    return (used*100+used+available-1)//(used+available)


def capacity_status():
    """Return a read-only snapshot of this station's build policy, never a reservation."""
    try:
        meta=POLICY.lstat()
    except FileNotFoundError:
        return {'managed':False}
    if not stat.S_ISREG(meta.st_mode) or meta.st_size>1024 or meta.st_mode&0o022:
        raise ValueError('unsafe station admission policy')
    info=json.loads(POLICY.read_bytes())
    if not isinstance(info,dict) or type(info.get('mount')) is not str:
        raise ValueError('invalid station admission policy')
    if set(info)=={'version','mount'} and info.get('version')=='build-v1':
        limit=75
    elif (set(info)=={'version','mount','disk_limit'} and info.get('version')=='build-v2' and
          type(info.get('disk_limit')) is int and info['disk_limit'] in (75,80,88)):
        limit=info['disk_limit']
    else:
        raise ValueError('invalid station admission policy')
    root=Path(info['mount'])
    if not root.is_absolute() or root.resolve(strict=True)!=root or not root.is_dir():
        raise ValueError('invalid station admission mount')
    fs=os.statvfs(root)
    disk=_used(fs.f_blocks-fs.f_bfree,fs.f_bavail)
    inodes=_used(fs.f_files-fs.f_ffree,fs.f_ffree)
    return dict(managed=True,disk_percent=disk,disk_limit=limit,inode_percent=inodes,
                inode_limit=90,available=(disk<limit and inodes<90))


class CapacityHold(RuntimeError):
    """The pre-admission check refused a build before creation of its version."""


def before_prepare():
    """Always re-read the station policy at the point of admission."""
    status=capacity_status()
    if status['managed'] and not status['available']:
        disk=status['disk_percent']
        inodes=status['inode_percent']
        limit=status['disk_limit']
        raise CapacityHold(f'station capacity hold before prepare (disk {disk}%, inode {inodes}%). '
                           f'Current policy requires disk < {limit}% and inode < 90%. '
                           'No version was created. Check p19 capacity, not a hard-coded threshold. '
                           'Do not create long wait loops. Retry prepare on the same version only after '
                           'the hold clears and no job is pending. Do not advance the version for this hold.')


class TrialCapacityHold(RuntimeError):
    """The host cannot start a new trial yet. A previous attempt cannot be parked."""


def before_trial():
    status=capacity_status()
    if status['managed'] and not status['available']:
        raise TrialCapacityHold(
            f"station capacity hold before trial (disk {status['disk_percent']}%, "
            f"inode {status['inode_percent']}%). No new trial started. "
            "Preserve the review and permit. Do not retry an uncertain operation.")


class AdmissionStopped(sp.CalledProcessError):
    """The host refused to start Docker. Keep this failure distinct from a task result."""

    def __init__(self,cmd,phase,disk,inodes):
        super().__init__(75,cmd)
        self.phase=phase
        self.disk=disk
        self.inodes=inodes

    def __str__(self):
        return f'host admission stopped before {self.phase} (disk {self.disk}%, inode {self.inodes}%, exit 75)'


def _notice(log):
    # Read a bounded prefix from the exact descriptor passed to the wrapper. Reject mixed output.
    try:
        log.flush()
        fd=log.fileno()
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size>80:
            return None
        raw=os.pread(fd,81,0)
    except (OSError,ValueError,AttributeError):
        return None
    match=re.fullmatch(rb'forge: disk (0|[1-9][0-9]?|100)%, inode (0|[1-9][0-9]?|100)%, admission stopped\n',raw)
    if not match:
        return None
    disk,inodes=map(int,match.groups())
    if disk>=75 or inodes>=90:
        return disk,inodes
    return None


def run(cmd,log,*,timeout,env=None):
    """Preserve the Docker exception unless the host guard wrote its sole refusal line."""
    kwargs={} if env is None else dict(env=env)
    try:
        return sp.run(cmd,stdout=log,stderr=sp.STDOUT,check=True,timeout=timeout,**kwargs)
    except sp.CalledProcessError as exc:
        phase={('docker','buildx','build'):'build',('docker','image','load'):'load'}.get(tuple(cmd[:3]))
        if tuple(cmd[:2])==('docker','build'):
            phase='build'
        if phase and exc.returncode==75:
            notice=_notice(log)
            if notice:
                raise AdmissionStopped(cmd,phase,*notice) from exc
        raise
