"""Read one explicitly configured local secret without following final symlinks."""
import os
import stat


class SecretFileError(ValueError):
    pass


def read_secret_file(path: str, *, max_bytes: int = 65536) -> str:
    try:
        if type(path) is not str or not os.path.isabs(path) or not path or "\x00" in path:
            raise ValueError
        if not hasattr(os, "O_NOFOLLOW"):
            raise ValueError
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > max_bytes):
                raise ValueError
            chunks = bytearray()
            while len(chunks) <= max_bytes:
                part = os.read(fd, min(4096, max_bytes + 1 - len(chunks)))
                if not part:
                    break
                chunks.extend(part)
            after = os.fstat(fd)
            if (not chunks or len(chunks) > max_bytes
                    or (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                    != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
                raise ValueError
            return chunks.decode("utf-8", "strict")
        finally:
            os.close(fd)
    except Exception:
        raise SecretFileError("SECRET_FILE_INVALID") from None
