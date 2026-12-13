"""GeoLook core：路径、锁、存储、异常。业务模块通过本包访问基础设施。"""

from .exceptions import (
    AnalysisError,
    ConfigError,
    GeoLookError,
    InvalidSlugError,
    LockTimeout,
    MigrationError,
    ProjectNotFoundError,
    SamplingError,
    StorageError,
    ValidationError,
)
from .locking import LockProvider, WindowsLockAdapter, PosixLockAdapter, file_lock, project_lock
from .paths import PathResolver, configure, project_dir, resolver
from .storage import (
    append_jsonl,
    atomic_write_text,
    read_json,
    read_jsonl,
    sha256_file,
    sha256_text,
    write_json,
    write_jsonl,
)

__all__ = [
    "GeoLookError", "ConfigError", "ProjectNotFoundError", "InvalidSlugError",
    "ValidationError", "StorageError", "LockTimeout", "SamplingError",
    "AnalysisError", "MigrationError",
    "LockProvider", "WindowsLockAdapter", "PosixLockAdapter", "file_lock", "project_lock",
    "PathResolver", "configure", "project_dir", "resolver",
    "sha256_file", "sha256_text", "atomic_write_text", "write_json", "read_json",
    "write_jsonl", "append_jsonl", "read_jsonl",
]
