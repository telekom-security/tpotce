"""Write bind-mounted nginx password files without replacing or exposing their inode."""
import errno
import grp
import os
import stat
import subprocess
import sys
from contextlib import contextmanager


def has_acl(fd, name):
    if not sys.platform.startswith("linux"):
        return False
    try:
        return bool(os.getxattr(fd, "system.posix_acl_" + name))
    except OSError as error:
        if error.errno not in (errno.ENODATA, errno.ENOTSUP):
            raise
        return False


def check_directory(fd):
    if has_acl(fd, "access") or has_acl(fd, "default"):
        raise OSError(errno.EPERM, "unexpected ACL on nginx directory; review its access and default ACLs")


def protect(fd, mode_limit=0o660):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError(errno.EINVAL, "not a single-link regular file")
    if has_acl(fd, "access"):
        # chmod's group bits are the ACL *mask*, not necessarily the owning group.
        os.removexattr(fd, "system.posix_acl_access")
        info = os.fstat(fd)
    # Before installation there is no shared admin group: keep the owner's copy private.
    try:
        gid = grp.getgrnam("tpot").gr_gid
    except KeyError:
        gid = None
    if gid not in (None, 2000):
        raise OSError(errno.EINVAL, "unexpected gid for tpot")
    mode = stat.S_IMODE(info.st_mode)
    if gid is not None and info.st_gid != gid:
        if mode != 0o600:
            os.fchmod(fd, 0o600)
            mode = 0o600
        os.fchown(fd, -1, gid)
    wanted = mode_limit & (0o660 if gid is not None else 0o600)
    # A group administrator can write an existing correctly protected file, not chmod it.
    if mode != wanted:
        os.fchmod(fd, wanted)


@contextmanager
def web_directory(path):
    # The data root may be configured by the admin, but nginx/conf must be real directories.
    nginx, conf = os.path.split(os.fspath(path).rstrip("/"))
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(nginx or ".", dir_flags)
    try:
        check_directory(parent)
        directory = os.open(conf or ".", dir_flags, dir_fd=parent)
        try:
            check_directory(directory)
            yield directory
        finally:
            os.close(directory)
    finally:
        os.close(parent)


def regular_at(directory, name, flags):
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise OSError(errno.EINVAL, "not a single-link regular file", name)
    return fd


def open_regular(path, flags):
    folder, name = os.path.split(path)
    with web_directory(folder) as directory:
        return regular_at(directory, name, flags)


def initial_tls(path, publish=False):
    """Resolve only states left by first issuance. Never unlink a live name."""
    names = ("nginx.key", "nginx.crt")
    key = names[0]
    stage = ".initial-tls"

    def require(condition):
        if not condition:
            raise OSError(errno.EPERM, f"ambiguous {path}/{stage}; inspect before restarting")

    with web_directory(path) as cert:
        work = os.open(stage, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=cert)
        try:
            owner = os.geteuid()
            info = os.fstat(work)
            require(info.st_uid == owner and stat.S_IMODE(info.st_mode) & 0o777 == 0o700)
            check_directory(work)
            staged = {n: os.stat(n, dir_fd=work, follow_symlinks=False) for n in os.listdir(work)}
            require(staged.keys() <= set(names))
            live = {}
            for name in names:
                try:
                    live[name] = os.stat(name, dir_fd=cert, follow_symlinks=False)
                except FileNotFoundError:
                    pass
            for name, item in live.items():
                require(stat.S_ISREG(item.st_mode) and item.st_size and item.st_nlink == 1 + (name in staged))
            for name, item in staged.items():
                require(stat.S_ISREG(item.st_mode) and item.st_uid == owner and not item.st_mode & 0o077
                        and item.st_nlink == 1 + (name in live)
                        and (name not in live or os.path.samestat(item, live[name])))
            if publish or len(live) == 1:
                require(set(staged) == set(names) and all(item.st_size for item in staged.values()))
                require(not live if publish else set(live) == {key})
            if publish or (live and staged):
                public = []
                for name in names:
                    source = work if name in staged else cert
                    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=source), "rb") as src:
                        os.fsync(src.fileno())
                        if not publish:
                            # Older issuers did not sync the staged pair before linking the key.
                            args = (["pkey", "-pubout", "-passin", "pass:"] if name == key
                                    else ["x509", "-noout", "-pubkey"])
                            result = subprocess.run(["openssl", *args], stdin=src, capture_output=True)
                            require(result.returncode == 0 and result.stdout)
                            public.append(result.stdout)
                require(publish or public[0] == public[1])
                os.fsync(work)
                os.fsync(cert)
                for name in names:
                    if name not in live:
                        os.link(name, name, src_dir_fd=work, dst_dir_fd=cert, follow_symlinks=False)
                        os.fsync(cert)
            # With nothing published, the generator may have died mid-write: discard
            # its private files. Otherwise persist the live links before dropping ours.
            os.fsync(cert)
            for name in staged:
                os.unlink(name, dir_fd=work)
            os.fsync(work)
            require(os.path.samestat(info, os.stat(stage, dir_fd=cert, follow_symlinks=False)))
            os.rmdir(stage, dir_fd=cert)
            os.fsync(cert)
        finally:
            os.close(work)


def check_tree(path):
    # Before a recursive ownership/mode pass: refuse links, including hard links,
    # and do not let chmod re-enable an old named ACL on a key or recovery file.
    try:
        with web_directory(path) as directory:
            for entry in os.listdir(directory):
                if not entry.startswith(("nginxpasswd", "lswebpasswd", "nginx.key", "nginx.crt")):
                    continue
                with os.fdopen(regular_at(directory, entry, os.O_RDONLY), "rb") as handle:
                    if not entry.startswith("nginx.crt"):
                        fd = handle.fileno()
                        protect(fd, os.fstat(fd).st_mode & 0o660)
    except FileNotFoundError:
        if os.path.lexists(path):
            raise


def protect_existing(path):
    try:
        fd = open_regular(path, os.O_WRONLY)
    except FileNotFoundError:
        return
    try:
        protect(fd)
    finally:
        os.close(fd)


def open_passwd(path, append=False):
    fd = open_regular(path, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else 0))
    try:
        protect(fd)
        if not append:
            os.ftruncate(fd, 0)
        return os.fdopen(fd, "a" if append else "w", encoding="utf-8")
    except BaseException:
        os.close(fd)
        raise


if __name__ == "__main__":
    try:
        if sys.argv[1] in ("recover-tls", "publish-tls"):
            initial_tls(sys.argv[2], publish=sys.argv[1] == "publish-tls")
        elif sys.argv[1] == "tree":
            for path in sys.argv[2:]:
                check_tree(path)
        elif sys.argv[1] == "check":
            protect_existing(sys.argv[2])
        elif sys.argv[1] in ("append", "write"):
            data = sys.stdin.read()
            with open_passwd(sys.argv[2], append=sys.argv[1] == "append") as out:
                out.write(data)
        else:
            sys.exit("unknown nginx credential operation")
    except OSError as error:
        sys.exit(error.strerror)
