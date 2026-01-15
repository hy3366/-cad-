from typing import List, Dict, Any, Optional
from datetime import datetime
from dxf_processor import *
# 在文件开头添加正确的日志导入
import logging

# 每个模块都应该有自己的logger实例
logger = logging.getLogger(__name__)

class RoadDataManager:
    """路段数据专用管理器"""
    
    def __init__(self, db_manager):
        self.db = db_manager
    
    def _load_dxf_from_database(self, road_name: str) -> Optional[DXFAnalysisResult]:
        """从数据库加载DXF分析结果 - 修复版本"""
        try:
            # 获取元数据 - 修复查询结果处理
            meta_query = "SELECT * FROM road_drawings WHERE road_name = %s"
            meta_result = self.db.execute_query(meta_query, (road_name,))
            
            if not meta_result:
                return None
            
            # 处理查询结果（可能是元组或字典）
            if isinstance(meta_result[0], tuple):
                # 如果是元组，手动映射到字典
                meta = self._tuple_to_metadata_dict(meta_result[0])
            else:
                meta = meta_result[0]
            
            # 获取实体数据
            entities_query = "SELECT * FROM road_entities WHERE road_name = %s"
            entities_result = self.db.execute_query(entities_query, (road_name,))
            
            if not entities_result:
                return None
            
            # 转换实体数据
            entities_data = []
            for row in entities_result:
                if isinstance(row, tuple):
                    entity_dict = self._tuple_to_entity_dict(row)
                else:
                    entity_dict = row
                entities_data.append(entity_dict)
            
            # 重建DXFAnalysisResult对象
            analysis_result = self._rebuild_dxf_analysis(meta, entities_data, road_name)
            
            logger.info(f"✅ 从数据库成功重建DXF分析结果: {road_name}")
            return analysis_result
            
        except Exception as e:
            logger.error(f"❌❌ 从数据库加载DXF数据失败: {e}")
            import traceback
            logger.error(f"❌❌ 详细错误: {traceback.format_exc()}")
            return None
    def _tuple_to_metadata_dict(self, tuple_row: tuple) -> Dict[str, Any]:
        """将元组转换为元数据字典"""
        # 假设列顺序与数据库表结构一致
        return {
            'id': tuple_row[0] if len(tuple_row) > 0 else None,
            'road_name': tuple_row[1] if len(tuple_row) > 1 else '',
            'drawing_path': tuple_row[2] if len(tuple_row) > 2 else '',
            'file_hash': tuple_row[3] if len(tuple_row) > 3 else '',
            'drawing_name': tuple_row[4] if len(tuple_row) > 4 else '',
            'entity_count': tuple_row[5] if len(tuple_row) > 5 else 0,
            'bounds_min_x': tuple_row[6] if len(tuple_row) > 6 else 0,
            'bounds_min_y': tuple_row[7] if len(tuple_row) > 7 else 0,
            'bounds_max_x': tuple_row[8] if len(tuple_row) > 8 else 0,
            'bounds_max_y': tuple_row[9] if len(tuple_row) > 9 else 0,
            'processing_id': tuple_row[10] if len(tuple_row) > 10 else f"db_{int(time.time())}",
            'processed_at': tuple_row[11] if len(tuple_row) > 11 else datetime.now().isoformat(),
            'spatial_grid_size': tuple_row[12] if len(tuple_row) > 12 else 100.0
        }
    
    def is_drawing_processed(self, road_name: str) -> bool:
        """检查图纸是否已处理"""
        query = "SELECT COUNT(*) as count FROM road_drawings WHERE road_name = %s"
        result = self.db.execute_query(query, (road_name,))
        return result[0]['count'] > 0 if result else False

    def _tuple_to_entity_dict(self, tuple_row: tuple) -> Dict[str, Any]:
        """将元组转换为实体字典"""
        return {
            'id': tuple_row[0] if len(tuple_row) > 0 else None,
            'road_name': tuple_row[1] if len(tuple_row) > 1 else '',
            'entity_type': tuple_row[2] if len(tuple_row) > 2 else 'OTHER',
            'content': tuple_row[3] if len(tuple_row) > 3 else '',
            'layer_name': tuple_row[4] if len(tuple_row) > 4 else '',
            'position_x': float(tuple_row[5]) if len(tuple_row) > 5 and tuple_row[5] is not None else 0.0,
            'position_y': float(tuple_row[6]) if len(tuple_row) > 6 and tuple_row[6] is not None else 0.0,
            'extracted_diameter': tuple_row[7] if len(tuple_row) > 7 else None,
            'extracted_length': float(tuple_row[8]) if len(tuple_row) > 8 and tuple_row[8] is not None else None,
            'extracted_method': tuple_row[9] if len(tuple_row) > 9 else '',
            'spatial_grid_x': tuple_row[10] if len(tuple_row) > 10 else 0,
            'spatial_grid_y': tuple_row[11] if len(tuple_row) > 11 else 0
        }
    
    def _rebuild_dxf_analysis(self, meta: Dict[str, Any], entities_data: List[Dict[str, Any]], road_name: str) -> DXFAnalysisResult:
        """重建DXF分析结果"""
        processed_at = meta.get('processed_at')
        try:
            if isinstance(processed_at, str):
                # 字符串类型直接转换
                analysis_time = datetime.fromisoformat(processed_at)
            elif isinstance(processed_at, datetime):
                # 如果是datetime对象直接使用
                analysis_time = processed_at
            else:
                # 其他类型使用当前时间
                analysis_time = datetime.now()
        except (ValueError, TypeError):
            # 格式错误或类型错误时使用当前时间
            logger.warning(f"无效的processed_at值: {processed_at}，使用当前时间替代")
            analysis_time = datetime.now()
        analysis_result = DXFAnalysisResult(
            processing_id=meta.get('processing_id', f"db_{road_name}"),
            dxf_path=meta.get('drawing_path', ''),
            file_hash=meta.get('file_hash', ''),
            analysis_time=analysis_time,
            processing_duration=0.0,
            bounds={
                'min_x': meta.get('bounds_min_x', 0),
                'min_y': meta.get('bounds_min_y', 0),
                'max_x': meta.get('bounds_max_x', 0),
                'max_y': meta.get('bounds_max_y', 0)
            }
        )
        
        # 重建实体列表
        entities = []
        for entity_data in entities_data:
            entity = DXFEntity(
                content=entity_data.get('content', ''),
                layer=entity_data.get('layer_name', ''),
                position_x=entity_data.get('position_x', 0),
                position_y=entity_data.get('position_y', 0),
                entity_type=entity_data.get('entity_type', 'OTHER'),
                extracted_diameter=entity_data.get('extracted_diameter'),
                extracted_length=entity_data.get('extracted_length'),
                extracted_method=entity_data.get('extracted_method')
            )
            entities.append(entity)
        
        analysis_result.all_entities = entities
        analysis_result.total_entities = len(entities)
        
        # 重新分类实体
        self._reclassify_entities(analysis_result)
        
        # 重新构建空间索引
        analysis_result.spatial_index = SpatialIndex(grid_size=meta.get('spatial_grid_size', 100.0))
        self._rebuild_spatial_index(analysis_result)
        
        return analysis_result
    
    def _reclassify_entities(self, analysis_result: DXFAnalysisResult):
        """重新分类实体并统计数量"""
        manholes = 0
        pipelines = 0
        others = 0
        
        for entity in analysis_result.all_entities:
            if entity.entity_type == "MANHOLE":
                manholes += 1
            elif entity.entity_type == "PIPELINE":
                pipelines += 1
            else:
                others += 1
        
        analysis_result.manholes_found = manholes
        analysis_result.pipelines_found = pipelines
        analysis_result.other_entities = others
    
    def _rebuild_spatial_index(self, analysis_result: DXFAnalysisResult):
        """重新构建空间索引"""
        for idx, entity in enumerate(analysis_result.all_entities):
            analysis_result.spatial_index.add_entity(
                entity.position_x, 
                entity.position_y, 
                idx,
                analysis_result.bounds['min_x'],
                analysis_result.bounds['min_y']
            )
    
    def save_drawing_metadata(self, road_name: str, metadata: Dict[str, Any]) -> bool:
        """保存路段图纸元数据"""
        query = """
        INSERT INTO road_drawings 
        (road_name, drawing_path, file_hash, drawing_name, entity_count, 
         bounds_min_x, bounds_min_y, bounds_max_x, bounds_max_y) 
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE 
            drawing_path = VALUES(drawing_path),
            file_hash = VALUES(file_hash),
            entity_count = VALUES(entity_count),
            updated_at = CURRENT_TIMESTAMP
        """
        
        params = (
            road_name,
            metadata.get('drawing_path'),
            metadata.get('file_hash'),
            metadata.get('drawing_name'),
            metadata.get('entity_count', 0),
            metadata.get('bounds_min_x'),
            metadata.get('bounds_min_y'),
            metadata.get('bounds_max_x'),
            metadata.get('bounds_max_y')
        )
        
        try:
            self.db.execute_query(query, params, fetch=False)
            logger.info(f"✅ 路段 '{road_name}' 元数据保存成功")
            return True
        except Exception as e:
            logger.error(f"❌ 路段 '{road_name}' 元数据保存失败: {e}")
            return False
    
    def batch_save_entities(self, road_name: str, entities: List[Dict[str, Any]]) -> bool:
        """修复的批量保存方法"""
        if not entities:
            return True
            
        query = """
        INSERT INTO road_entities 
        (road_name, entity_type, content, layer_name, position_x, position_y,
        extracted_diameter, extracted_length, extracted_method, spatial_grid_x, spatial_grid_y)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        
        # 准备批量数据
        params_list = []
        for entity in entities:
            params = (
                road_name,
                entity.get('entity_type', 'OTHER'),
                entity.get('content', ''),
                entity.get('layer_name', ''),
                entity.get('position_x', 0),
                entity.get('position_y', 0),
                entity.get('extracted_diameter'),
                entity.get('extracted_length'),
                entity.get('extracted_method', ''),
                entity.get('spatial_grid_x', 0),
                entity.get('spatial_grid_y', 0)
            )
            params_list.append(params)
        
        try:
            # 使用简单的连接方式
            conn = self.db.pool.get_connection()
            cursor = conn.cursor()
            
            # 分批插入
            batch_size = 50
            total_saved = 0
            
            for i in range(0, len(params_list), batch_size):
                batch = params_list[i:i + batch_size]
                try:
                    cursor.executemany(query, batch)
                    conn.commit()
                    total_saved += len(batch)
                    logger.info(f"✅ 批次 {i//batch_size + 1} 插入成功: {len(batch)} 条记录")
                except Exception as batch_error:
                    conn.rollback()
                    logger.error(f"❌ 批次 {i//batch_size + 1} 插入失败: {batch_error}")
                    # 记录失败的具体数据
                    for j, failed_params in enumerate(batch):
                        logger.error(f"❌ 失败数据 {j}: {failed_params}")
                    # 继续尝试下一批
                    continue
            
            cursor.close()
            conn.close()
            
            logger.info(f"✅ 路段 '{road_name}' 批量保存完成，总计 {total_saved} 个实体")
            return total_saved > 0  # 只要成功保存了部分数据就返回True
            
        except Exception as e:
            logger.error(f"❌❌ 路段 '{road_name}' 实体批量保存失败: {e}")
            # 确保连接被关闭
            try:
                if 'cursor' in locals() and cursor:
                    cursor.close()
                if 'conn' in locals() and conn:
                    conn.close()
            except:
                pass
            return False
    
    def get_road_entities(self, road_name: str, entity_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取指定路段的所有实体"""
        if entity_type:
            query = "SELECT * FROM road_entities WHERE road_name = %s AND entity_type = %s"
            params = (road_name, entity_type)
        else:
            query = "SELECT * FROM road_entities WHERE road_name = %s"
            params = (road_name,)
        
        try:
            results = self.db.execute_query(query, params)
            return results
        except Exception as e:
            logger.error(f"❌ 获取路段 '{road_name}' 实体失败: {e}")
            return []
    
    def check_drawing_exists(self, road_name: str) -> bool:
        """检查路段是否已预处理"""
        query = "SELECT 1 FROM road_drawings WHERE road_name = %s"
        
        try:
            result = self.db.execute_query(query, (road_name,))
            return len(result) > 0
        except Exception:
            return False