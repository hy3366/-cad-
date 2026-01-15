# core/preprocessor_adapter.py
import logging
from pathlib import Path
from pandas import DataFrame
from typing import Dict, Any, List, Optional
from datetime import datetime
from excel_processor import ExcelProcessor
from dxf_processor import DXFEntity, IndependentDXFProcessor, DXFAnalysisResult, SpatialIndex
import os
from road_data_manager import RoadDataManager
logger = logging.getLogger(__name__)

class PreprocessorAdapter:
    """
        预处理器适配器
        将独立的预处理器无缝集成到持久化架构中
    """
    
    def __init__(self, existing_processor: IndependentDXFProcessor, road_data_manager: RoadDataManager, excel_processor=None):
        self.dxf_processor = existing_processor
        self.road_manager = road_data_manager
        self.excel_processor = excel_processor or ExcelProcessor()
        self.BATCH_SIZE = 200  # 统一批处理大小常量
        self.TARGET_LAYERS = ['0污水井编号', '0非开挖-污水']  # 目标图层常量

    def is_drawing_processed(self, road_name: str)->bool:
        # 检查图纸是否已处理
        return self.road_manager.is_drawing_processed(road_name)

    def _save_dxf_to_database(self, road_name: str, analysis_result: DXFAnalysisResult, dxf_path: str):
        """将DXF分析结果保存到数据库"""
        try:
            # 1. 保存元数据
            metadata = {
                'drawing_path': dxf_path,
                'file_hash': analysis_result.file_hash,
                'drawing_name': Path(dxf_path).name,
                'entity_count': analysis_result.total_entities,
                'bounds_min_x': analysis_result.bounds['min_x'], # type: ignore
                'bounds_min_y': analysis_result.bounds['min_y'], # type: ignore
                'bounds_max_x': analysis_result.bounds['max_x'], # type: ignore
                'bounds_max_y': analysis_result.bounds['max_y'] # type: ignore
            }
            self.road_manager.save_drawing_metadata(road_name, metadata)
            
            # 2. 批量保存实体
            entities = []
            for entity in analysis_result.all_entities: # type: ignore
                # 计算空间网格位置
                grid_x = int((entity.position_x - analysis_result.bounds['min_x']) / self.dxf_processor.grid_size) # type: ignore
                grid_y = int((entity.position_y - analysis_result.bounds['min_y']) / self.dxf_processor.grid_size) # type: ignore
                
                entities.append({
                    'entity_type': entity.entity_type, # type: ignore
                    'content': entity.content,
                    'layer_name': entity.layer,
                    'position_x': entity.position_x,
                    'position_y': entity.position_y,
                    'extracted_diameter': entity.extracted_diameter,
                    'extracted_length': entity.extracted_length,
                    'extracted_method': entity.extracted_method,
                    'spatial_grid_x': grid_x,
                    'spatial_grid_y': grid_y
                })
            
            self.road_manager.batch_save_entities(road_name, entities)
            logger.info(f"💾 成功将 {road_name} 的DXF数据保存到数据库")
            
        except Exception as e:
            logger.error(f"❌ 保存DXF数据到数据库失败: {e}")

    def validate_excel_with_database(self, excel_table: DataFrame, road_name: str):
        """使用数据库数据验证Excel"""
        try:
            # 1. 处理Excel
            analysis_result = self._load_dxf_from_database(road_name)
            validated_excel_table = self.excel_processor.validate_excel(self.dxf_processor,excel_table,analysis_result)
            if validated_excel_table is None or validated_excel_table.empty:
                error_msg = "Excel处理失败或内容为空"
                logger.error({'status': 'error', 'message': error_msg, 'road_name': road_name})
                return {'status': 'error', 'message': error_msg, 'road_name': road_name}
            return {'status': 'success', 'message': 'Excel验证完成', 'road_name': road_name, "validated_excel_table":validated_excel_table}
            
        except Exception as e:
            logger.error(f"关联验证失败: {e}")
            return {'status': 'error', 'message': str(e), 'road_name': road_name, "validated_excel_table": None}

    def _request_user_drawing_path(self, road_name: str) -> Optional[str]:
        """请求用户输入图纸路径"""
        try:
            print(f"\n检测到路段 '{road_name}' 没有预处理数据，请提供图纸路径:")
            dxf_path = input("请输入DXF图纸路径 (直接回车取消): ").strip()
            
            if not dxf_path:
                return None
                
            # 验证路径有效性
            if not os.path.exists(dxf_path) or not dxf_path.lower().endswith('.dxf'):
                print(f"❌ 无效的DXF文件路径: {dxf_path}")
                return self._request_user_drawing_path(road_name)
                
            return dxf_path
        except Exception as e:
            logger.error(f"获取用户输入失败: {e}")
            return None
        
    def _load_dxf_from_database(self, road_name: str) -> Optional[DXFAnalysisResult]:
        """从数据库加载DXF分析结果"""
        try:
            
            # 获取元数据
            meta_query = "SELECT * FROM road_drawings WHERE road_name = %s"
            meta_result = self.road_manager.db.execute_query(meta_query, (road_name,))
            if not meta_result:
                return None
            meta = meta_result[0]
            
            # 获取实体数据
            entities_query = "SELECT * FROM road_entities WHERE road_name = %s"
            entities_data = self.road_manager.db.execute_query(entities_query, (road_name,))
            
            # 重建DXFAnalysisResult对象
            analysis_result = DXFAnalysisResult(
                processing_id=meta.get('processing_id', f"db_{road_name}"),
                dxf_path=meta.get('drawing_path', ''),
                file_hash=meta.get('file_hash', ''),
                analysis_time=datetime.fromisoformat(meta.get('processed_at')) 
                              if meta.get('processed_at') else datetime.now(),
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
            
            # 重新分类实体并构建空间索引
            self._reclassify_entities(analysis_result)
            analysis_result.spatial_index = SpatialIndex(grid_size=meta.get('spatial_grid_size', 100.0))
            self._rebuild_spatial_index(analysis_result)
            
            logger.info(f"✅ 从数据库成功重建DXF分析结果: {road_name}")
            return analysis_result
            
        except Exception as e:
            logger.error(f"❌❌ 从数据库加载DXF数据失败: {e}")
            return None

    def _count_entity_types(self, entities: List[Any]) -> Dict[str, int]:
        """统计实体类型分布（复用方法）"""
        entity_types = {}
        for entity in entities:
            etype = entity.get('entity_type', 'UNKNOWN') if isinstance(entity, dict) else 'TUPLE'
            entity_types[etype] = entity_types.get(etype, 0) + 1
        return entity_types

    def _reclassify_entities(self, analysis_result: DXFAnalysisResult):
        """重新分类实体并统计数量"""
        manholes = 0
        pipelines = 0
        others = 0
        
        for entity in analysis_result.all_entities: # type: ignore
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
        for idx, entity in enumerate(analysis_result.all_entities): # type: ignore
            analysis_result.spatial_index.add_entity( # type: ignore
                entity.position_x, 
                entity.position_y, 
                idx,
                analysis_result.bounds['min_x'], # type: ignore
                analysis_result.bounds['min_y'] # type: ignore
            )     
    
    def _execute_batch_query(self, query: str, params_list: List[tuple], data_type: str) -> bool:
        """执行批量查询（统一批处理逻辑）"""
        if not params_list:
            return True 
        try:
            total_saved = 0
            for i in range(0, len(params_list), self.BATCH_SIZE):
                batch = params_list[i:i + self.BATCH_SIZE]
                try:
                    self.road_manager.db.execute_query(query, batch, fetch=False)
                    total_saved += len(batch)
                    logger.info(f"✅ 第 {i//self.BATCH_SIZE + 1} 批{data_type}保存成功: {len(batch)} 条记录")
                except Exception as batch_error:
                    logger.error(f"❌❌ 第 {i//self.BATCH_SIZE + 1} 批{data_type}保存失败: {batch_error}")
                    continue
            
            logger.info(f"✅ {data_type}数据保存完成，总计 {total_saved} 条记录")
            return total_saved > 0
        except Exception as e:
            logger.error(f"❌❌ {data_type}批量保存失败: {e}")
            return False