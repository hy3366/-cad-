import os
import configparser
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, Dict, Any
import logging

# 设置日志
logger = logging.getLogger(__name__)

@dataclass
class DatabaseConfig:
    """数据库配置数据类"""
    host: str = "localhost"
    port: int = 3306
    user: str = "root"
    password: str = "123"
    database: str = "cad_processing_db"
    charset: str = "utf8mb4"
    
    # 连接池配置
    pool_size: int = 10
    max_overflow: int = 20
    pool_timeout: int = 30
    pool_recycle: int = 3600

@dataclass
class PreprocessingConfig:
    """预处理配置数据类"""
    grid_size: float = 100.0
    search_radius_factor: float = 0.3
    max_workers: int = 4
    default_layers: Optional[dict] = None
    
    def __post_init__(self):
        if self.default_layers is None:
            self.default_layers = {
                'manhole': "0污水井编号",
                'pipeline': "0非开挖-污水",
                'other': "0其他标注"
            }

@dataclass
class PathConfig:
    """路径配置数据类"""
    drawing_base: Optional[Path] = None
    excel_base: Optional[Path] = None
    output_base: Optional[Path] = None
    log_dir: Optional[Path] = None
    
    def __post_init__(self):
        # 设置默认路径
        if self.drawing_base is None:
            self.drawing_base = Path("data/drawings")
        if self.excel_base is None:
            self.excel_base = Path("data/excel")
        if self.output_base is None:
            self.output_base = Path("output")
        if self.log_dir is None:
            self.log_dir = Path("logs")
        
        # 创建目录
        self.drawing_base.mkdir(parents=True, exist_ok=True)
        self.excel_base.mkdir(parents=True, exist_ok=True)
        self.output_base.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

@dataclass
class AppConfig:
    """应用程序主配置"""
    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    
    # 子配置
    database: Optional[DatabaseConfig] = None
    preprocessing: Optional[PreprocessingConfig] = None
    paths: Optional[PathConfig] = None
    def to_dict(self) -> Dict[str, Any]:
        """将配置转换为可序列化的字典"""
        return {
            'environment': self.environment,
            'debug': self.debug,
            'log_level': self.log_level,
            'database': {
                'host': self.database.host,
                'port': self.database.port,
                'user': self.database.user,
                'password': self.database.password,
                'database': self.database.database,
                'charset': self.database.charset
            } if self.database else None,
            'preprocessing': {
                'grid_size': self.preprocessing.grid_size,
                'search_radius_factor': self.preprocessing.search_radius_factor,
                'max_workers': self.preprocessing.max_workers
            } if self.preprocessing else None,
            'paths': {
                'drawing_base': str(self.paths.drawing_base) if self.paths.drawing_base else None,
                'excel_base': str(self.paths.excel_base) if self.paths.excel_base else None,
                'output_base': str(self.paths.output_base) if self.paths.output_base else None,
                'log_dir': str(self.paths.log_dir) if self.paths.log_dir else None
            } if self.paths else None
        }
    def __post_init__(self):
        if self.database is None:
            self.database = DatabaseConfig()
        if self.preprocessing is None:
            self.preprocessing = PreprocessingConfig()
        if self.paths is None:
            self.paths = PathConfig()


class ConfigManager:
    """
    智能配置管理器
    支持环境变量、配置文件、默认值的优先级合并
    """
    
    def __init__(self, config_file: str = None, environment: str = None):# type: ignore
        self.config_file = config_file
        self.environment = environment or os.getenv('APP_ENV', 'development')
        self.config = AppConfig(environment=self.environment)
    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'ConfigManager':
        """从字典创建配置管理器"""
        config = AppConfig(
            environment=config_dict.get('environment', 'development'),
            debug=config_dict.get('debug', False),
            log_level=config_dict.get('log_level', 'INFO')
        )
        
        # 数据库配置
        db_dict = config_dict.get('database')
        if db_dict:
            config.database = DatabaseConfig(**db_dict)
        
        # 预处理配置
        prep_dict = config_dict.get('preprocessing')
        if prep_dict:
            config.preprocessing = PreprocessingConfig(** prep_dict)
        
        # 路径配置
        path_dict = config_dict.get('paths')
        if path_dict:
            config.paths = PathConfig(
                drawing_base=Path(path_dict['drawing_base']) if path_dict.get('drawing_base') else None,
                excel_base=Path(path_dict['excel_base']) if path_dict.get('excel_base') else None,
                output_base=Path(path_dict['output_base']) if path_dict.get('output_base') else None,
                log_dir=Path(path_dict['log_dir']) if path_dict.get('log_dir') else None
            )
        
        manager = cls()
        manager.config = config
        return manager   
    def load_config(self) -> AppConfig:
        """加载配置（环境变量 > 配置文件 > 默认值）"""
        logger.info(f"🔧 加载配置，环境: {self.environment}")
        
        # 1. 首先加载默认配置
        self._set_defaults()
        
        # 2. 从配置文件加载
        config_file = self._find_config_file()
        if config_file:
            self._load_from_ini(config_file)
        
        # 3. 从环境变量覆盖
        self._load_from_env()
        
        # 4. 验证配置
        self._validate_config()
        
        logger.info("✅ 配置加载完成")
        return self.config
    
    def _set_defaults(self):
        """设置默认配置"""
        # 根据环境设置调试模式
        self.config.debug = (self.environment == "development")
        self.config.log_level = "DEBUG" if self.config.debug else "INFO"
    
    def _find_config_file(self) -> Optional[Path]:
        """查找配置文件"""
        possible_files = []
        
        if self.config_file:
            possible_files.append(Path(self.config_file))
        
        # 环境特定配置
        possible_files.extend([
            Path(f"config/{self.environment}.ini"),
            Path(f"config/config.ini"),
            Path("config.ini"),
        ])
        
        for file_path in possible_files:
            if file_path.exists():
                logger.info(f"📁 找到配置文件: {file_path}")
                return file_path
        
        logger.warning("⚠️ 未找到配置文件，使用默认配置")
        return None
    
    def _load_from_ini(self, config_path: Path):
        """从INI配置文件加载配置"""
        try:
            parser = configparser.ConfigParser()
            parser.read(config_path, encoding='utf-8')
            
            # 数据库配置
            if 'database' in parser:
                db_section = parser['database']
                self.config.database.host = db_section.get('host', self.config.database.host)# type: ignore
                self.config.database.port = db_section.getint('port', self.config.database.port)# type: ignore
                self.config.database.user = db_section.get('user', self.config.database.user)# type: ignore
                self.config.database.password = db_section.get('password', self.config.database.password)# type: ignore
                self.config.database.database = db_section.get('database', self.config.database.database)# type: ignore
            
            # 预处理配置
            if 'preprocessing' in parser:
                prep_section = parser['preprocessing']
                self.config.preprocessing.grid_size = prep_section.getfloat('grid_size', self.config.preprocessing.grid_size)# type: ignore
                self.config.preprocessing.search_radius_factor = prep_section.getfloat('search_radius_factor', self.config.preprocessing.search_radius_factor)# type: ignore
                self.config.preprocessing.max_workers = prep_section.getint('max_workers', self.config.preprocessing.max_workers)# type: ignore
            
            # 路径配置
            if 'paths' in parser:
                path_section = parser['paths']
                if 'drawing_base' in path_section:
                    self.config.paths.drawing_base = Path(path_section['drawing_base'])# type: ignore
                if 'excel_base' in path_section:
                    self.config.paths.excel_base = Path(path_section['excel_base'])# type: ignore
                if 'output_base' in path_section:
                    self.config.paths.output_base = Path(path_section['output_base'])# type: ignore
            
            # 应用配置
            if 'app' in parser:
                app_section = parser['app']
                self.config.environment = app_section.get('environment', self.config.environment)
                self.config.debug = app_section.getboolean('debug', self.config.debug)
                self.config.log_level = app_section.get('log_level', self.config.log_level)
                
            logger.info(f"✅ 配置文件加载成功: {config_path}")
            
        except Exception as e:
            logger.error(f"❌ 配置文件解析失败 {config_path}: {e}")
    
    def _load_from_env(self):
        """从环境变量加载配置"""
        # 数据库配置
        self.config.database.host = os.getenv('DB_HOST', self.config.database.host)# type: ignore
        self.config.database.port = int(os.getenv('DB_PORT', self.config.database.port))# type: ignore
        self.config.database.user = os.getenv('DB_USER', self.config.database.user)# type: ignore
        self.config.database.password = os.getenv('DB_PASSWORD', self.config.database.password)# type: ignore
        self.config.database.database = os.getenv('DB_NAME', self.config.database.database)# type: ignore
        
        # 应用配置
        self.config.environment = os.getenv('APP_ENV', self.config.environment)
        self.config.debug = os.getenv('DEBUG', str(self.config.debug)).lower() == 'true'
        self.config.log_level = os.getenv('LOG_LEVEL', self.config.log_level)
    
    def _validate_config(self):
        """验证配置完整性"""
        # 检查必要配置
        if not self.config.database.password:# type: ignore
            logger.warning("⚠️ 数据库密码未设置，使用空密码")
        
        # 检查路径可访问性
        if not self.config.paths.drawing_base.exists():# type: ignore
            logger.warning(f"⚠️ 图纸基础路径不存在: {self.config.paths.drawing_base}")# type: ignore
        
        if not self.config.paths.excel_base.exists():# type: ignore
            logger.warning(f"⚠️ Excel基础路径不存在: {self.config.paths.excel_base}")# type: ignore
    
    def create_sample_config(self, file_path: str = "config/sample.ini"):
        """创建示例配置文件"""
        config = configparser.ConfigParser()
        
        # 应用配置
        config['app'] = {
            'environment': 'development',
            'debug': 'true',
            'log_level': 'DEBUG'
        }
        
        # 数据库配置
        config['database'] = {
            'host': 'localhost',
            'port': '3306',
            'user': 'root',
            'password': 'your_mysql_password_here',
            'database': 'cad_processing_db',
            'charset': 'utf8mb4'
        }
        
        # 预处理配置
        config['preprocessing'] = {
            'grid_size': '100.0',
            'search_radius_factor': '0.3',
            'max_workers': '4'
        }
        
        # 路径配置
        config['paths'] = {
            'drawing_base': 'data/drawings',
            'excel_base': 'data/excel',
            'output_base': 'output'
        }
        
        # 确保目录存在
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        
        with open(file_path, 'w', encoding='utf-8') as f:
            config.write(f)
        
        logger.info(f"✅ 示例配置文件已创建: {file_path}")
        return file_path
    
    def get_summary(self) -> Dict[str, Any]:
        """获取配置摘要（安全版本，不包含密码）"""
        return {
            'environment': self.config.environment,
            'debug': self.config.debug,
            'log_level': self.config.log_level,
            'database': {
                'host': self.config.database.host, # type: ignore
                'port': self.config.database.port,# type: ignore
                'user': self.config.database.user,# type: ignore
                'database': self.config.database.database,# type: ignore
                'pool_size': self.config.database.pool_size# type: ignore
            },
            'preprocessing': {
                'grid_size': self.config.preprocessing.grid_size,# type: ignore
                'search_radius_factor': self.config.preprocessing.search_radius_factor,# type: ignore
                'max_workers': self.config.preprocessing.max_workers# type: ignore
            },
            'paths': {
                'drawing_base': str(self.config.paths.drawing_base),# type: ignore
                'excel_base': str(self.config.paths.excel_base),# type: ignore
                'output_base': str(self.config.paths.output_base),# type: ignore
                'log_dir': str(self.config.paths.log_dir)# type: ignore
            }
        }

