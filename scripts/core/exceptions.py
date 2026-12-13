"""GeoLook 统一异常体系。

阶段 2 引入。所有新模块抛出本项目异常，便于 CLI 层统一转成用户可读信息；
旧模块仍可抛原生异常，通过兼容层逐步收敛。
"""


class GeoLookError(Exception):
    """所有 GeoLook 业务异常的基类。"""


class ConfigError(GeoLookError):
    """项目配置缺失、损坏或不合法。"""


class ProjectNotFoundError(ConfigError):
    """项目不存在。"""


class InvalidSlugError(ConfigError):
    """项目标识不合法。"""


class ValidationError(GeoLookError):
    """数据不符合 Schema 契约。"""


class StorageError(GeoLookError):
    """读写文件失败。"""


class LockTimeout(GeoLookError):
    """获取文件锁超时。"""


class SamplingError(GeoLookError):
    """采样失败（网络、平台返回、保存失败等）。"""


class AnalysisError(GeoLookError):
    """分析器执行或结构化输出校验失败。"""


class MigrationError(GeoLookError):
    """旧项目迁移失败或校验不通过。"""
