"""Write bind-mounted nginx password files without replacing or exposing their inode."""
import errno
import grp
import os
import stat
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
        if sys.argv[1] == "tree":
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
