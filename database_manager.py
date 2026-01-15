import mysql.connector
from mysql.connector import pooling, errorcode
import logging
import time
from typing import Optional, Dict, Any, List
from contextlib import contextmanager

# 配置日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class DatabaseManager:
    """
    高级数据库连接管理器
    支持连接池、自动重试、错误处理
    """
    
    def __init__(self, config):
        self.config = config
        self.pool = None
        self.connection_params = None
        self._initialize_connection_pool()
    
    def _initialize_connection_pool(self):
        """初始化数据库连接池"""
        self.connection_params = {
            'host': self.config.host,
            'port': self.config.port,
            'user': self.config.user,
            'password': self.config.password,
            'database': self.config.database,
            'charset': self.config.charset,
            'autocommit': False,
            'pool_size': self.config.pool_size,
            'pool_name': 'cad_processor_pool',
            'pool_reset_session': True
        }
        
        try:
            self.pool = pooling.MySQLConnectionPool(**self.connection_params)
            logger.info(f"✅ 数据库连接池初始化成功 (大小: {self.config.pool_size})")
            
        except mysql.connector.Error as err:
            logger.error(f"❌ 数据库连接池初始化失败: {err}")
            raise
    
    @contextmanager
    def get_connection(self, max_retries: int = 3):
        """
        获取数据库连接的上下文管理器
        支持自动重试和错误处理
        """
        connection = None
        last_exception = None
        
        for attempt in range(max_retries):
            try:
                connection = self.pool.get_connection() # type: ignore
                if connection.is_connected():
                    yield connection
                    return
                    
            except mysql.connector.Error as err:
                last_exception = err
                logger.warning(f"⚠️ 数据库连接失败 (尝试 {attempt + 1}/{max_retries}): {err}")
                
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # 指数退避
                    logger.info(f"⏳ 等待 {wait_time} 秒后重试...")
                    time.sleep(wait_time)
                    
                # 检查特定错误条件
                if err.errno == errorcode.CR_SERVER_GONE_ERROR:
                    self._reconnect_pool()
                    
            finally:
                if connection and connection.is_connected():
                    connection.close()
        
        # 所有重试都失败
        logger.error(f"❌ 数据库连接最终失败: {last_exception}")
        raise last_exception if last_exception else Exception("数据库连接失败")
    
    def _reconnect_pool(self):
        """重新连接池（处理服务器重启等情况）"""
        logger.info("🔄 重新初始化数据库连接池...")
        try:
            if self.pool:
                self.pool._remove_connections()
            self._initialize_connection_pool()
        except Exception as e:
            logger.error(f"❌ 连接池重连失败: {e}")
            raise
    
    def execute_query(self, query: str, params: Optional[tuple] = None, fetch: bool = True, return_dict: bool = True):
        """修复的查询执行方法 - 支持返回字典格式"""
        try:
            with self.get_connection() as conn:
                # 根据return_dict参数决定游标类型
                if return_dict:
                    cursor = conn.cursor(dictionary=True)
                else:
                    cursor = conn.cursor()
                
                try:
                    cursor.execute(query, params or ())
                    
                    if fetch and query.strip().lower().startswith('select'):
                        result = cursor.fetchall()
                        # 确保返回字典格式
                        if return_dict and result and isinstance(result[0], tuple):
                            # 如果是元组，转换为字典
                            columns = [col[0] for col in cursor.description]
                            result = [dict(zip(columns, row)) for row in result]
                    else:
                        conn.commit()
                        result = cursor.rowcount
                    
                    return result
                    
                except Exception as e:
                    conn.rollback()
                    logger.error(f"❌❌❌❌ 查询执行失败: {e}")
                    logger.error(f"❌❌ 查询: {query}")
                    logger.error(f"❌❌ 参数: {params}")
                    raise
                finally:
                    if cursor:
                        cursor.close()
                        
        except Exception as e:
            logger.error(f"❌❌❌❌ 数据库连接或查询失败: {e}")
            raise
    
    def health_check(self) -> Dict[str, Any]:
        """修复后的健康检查方法"""
        try:
            with self.get_connection() as conn:
                # 关键修改：添加 dictionary=True 参数
                cursor = conn.cursor(dictionary=True)
                cursor.execute("SELECT 1 as health, NOW() as timestamp")
                result = cursor.fetchone()
                cursor.close()
                
                # 添加类型安全检查
                if isinstance(result, dict) and 'health' in result:
                    return {
                        'status': 'healthy',
                        'timestamp': result['timestamp'],
                        'connection_count': self.pool.pool_size if hasattr(self.pool, 'pool_size') else 'unknown' # type: ignore
                    }
                else:
                    return {
                        'status': 'healthy', 
                        'note': '健康检查返回非字典格式，但连接正常',
                        'raw_result': str(result)
                    }
                    
        except Exception as e:
            return {
                'status': 'unhealthy', 
                'error': str(e),
                'error_type': type(e).__name__
            }
