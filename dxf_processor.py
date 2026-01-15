import ezdxf
import re
import os
import time
import hashlib
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
from collections import defaultdict
from dataclasses import dataclass, asdict
from datetime import datetime
import json

logger = logging.getLogger(__name__)

@dataclass
class DXFEntity:
    """DXF实体数据类"""
    """MPELINE实体数据类"""
    content: str                    # 实体文本内容
    layer: str   
    entity_type: str                  # 图层名称
    position_x: float               # X坐标
    position_y: float               # Y坐标
    extracted_diameter: Optional[int] = None    # 提取的管径
    extracted_length: Optional[float] = None    # 提取的长度
    extracted_method: Optional[str] = None     # 提取的施工方法


@dataclass
class MANHOLEEntity:
    """MANHOLE实体数据类"""
    content: str                    # 实体文本内容
    layer: str                      # 图层名称
    position_x: float               # X坐标
    position_y: float               # Y坐标

@dataclass
class PIPELINEEntity:
    """MPELINE实体数据类"""
    content: str                    # 实体文本内容
    layer: str                      # 图层名称
    position_x: float               # X坐标
    position_y: float               # Y坐标
    extracted_diameter: Optional[int] = None    # 提取的管径
    extracted_length: Optional[float] = None    # 提取的长度
    extracted_method: Optional[str] = None     # 提取的施工方法

@dataclass
class SpatialIndex:
    """空间索引数据类"""
    grid_size: float = 100.0
    grid_data: Dict[Tuple[int, int], List[int]] = None  # 网格坐标 -> 实体索引列表# type: ignore
    
    def __post_init__(self):
        if self.grid_data is None:
            self.grid_data = defaultdict(list)
    
    def add_entity(self, x: float, y: float, entity_index: int, min_x: float, min_y: float):
        """添加实体到空间索引"""
        grid_x = int((x - min_x) / self.grid_size)
        grid_y = int((y - min_y) / self.grid_size)
        self.grid_data[(grid_x, grid_y)].append(entity_index)
    
    def get_nearby_entities(self, x: float, y: float, min_x: float, min_y: float, 
                           search_radius: float = 50.0) -> List[int]:
        """获取指定点附近的实体索引"""
        center_grid_x = int((x - min_x) / self.grid_size)
        center_grid_y = int((y - min_y) / self.grid_size)
        
        # 计算搜索范围（网格数）
        grid_radius = int(search_radius / self.grid_size) + 1
        
        nearby_indices = []
        for dx in range(-grid_radius, grid_radius + 1):
            for dy in range(-grid_radius, grid_radius + 1):
                grid_key = (center_grid_x + dx, center_grid_y + dy)
                if grid_key in self.grid_data:
                    nearby_indices.extend(self.grid_data[grid_key])
        
        return list(set(nearby_indices))  # 去重

@dataclass
class DXFAnalysisResult:
    """DXF分析结果"""
    processing_id: str              # 处理唯一标识
    dxf_path: str                   # DXF文件路径
    file_hash: str                  # 文件哈希（用于去重）
    analysis_time: datetime         # 分析时间
    processing_duration: float     # 处理耗时（秒）
    
    # 图纸边界信息
    bounds: Optional[Dict[str, float]] = None  # min_x, min_y, max_x, max_y
    
    # 实体统计
    total_entities: int = 0
    manholes_found: int = 0
    pipelines_found: int = 0
    other_entities: int = 0
    
    # 实体数据
    all_entities: Optional[List[DXFEntity]] = None
    spatial_index: Optional[SpatialIndex] = None
    
    def __post_init__(self):
        if self.bounds is None:
            self.bounds = {}
        if self.all_entities is None:
            self.all_entities = []
        if self.spatial_index is None:
            self.spatial_index = SpatialIndex()
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典（用于序列化）"""
        return {
            'processing_id': self.processing_id,
            'dxf_path': self.dxf_path,
            'file_hash': self.file_hash,
            'analysis_time': self.analysis_time.isoformat(),
            'processing_duration': self.processing_duration,
            'bounds': self.bounds,
            'total_entities': self.total_entities,
            'manholes_found': self.manholes_found,
            'pipelines_found': self.pipelines_found,
            'other_entities': self.other_entities,
            'all_entities': [asdict(entity) for entity in self.all_entities],# type: ignore
            'spatial_index': {
                'grid_size': self.spatial_index.grid_size,# type: ignore
                'grid_data': {f"{k[0]},{k[1]}": v for k, v in self.spatial_index.grid_data.items()}# type: ignore
            }
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'DXFAnalysisResult':
        """从字典重建实例"""
        # 重建时间对象
        data['analysis_time'] = datetime.fromisoformat(data['analysis_time'])
        
        # 重建实体列表
        entities = [DXFEntity(**entity_data) for entity_data in data['all_entities']]
        data['all_entities'] = entities
        
        # 重建空间索引
        spatial_index = SpatialIndex(grid_size=data['spatial_index']['grid_size'])
        grid_data = {}
        for k, v in data['spatial_index']['grid_data'].items():
            x, y = map(int, k.split(','))
            grid_data[(x, y)] = v
        spatial_index.grid_data = grid_data
        data['spatial_index'] = spatial_index
        
        return cls(**data)

class IndependentDXFProcessor:
    """
    独立DXF预处理器
    专注于DXF文件预处理和空间索引构建，与Excel验证完全解耦
    """
    
    def __init__(self, grid_size: float = 100.0):
        self.grid_size = grid_size
        # 预编译正则表达式
        self.diameter_pattern = re.compile(r'd\s*(\d+)', re.IGNORECASE)
        self.length_pattern = re.compile(r'(\d+(?:\.\d+)?)\s*m', re.IGNORECASE)
        self.method_pattern = re.compile(r'(?![\s\S]*环)[\u4e00-\u9fff]+') # 这儿应该加入去除特定内容的方式
        
        
        # 分类规则， 这里没看懂
        self.manhole_keywords = ['ws', '井', 'manhole', '检查井', '污水井']
        self.pipeline_keywords = ['d', 'dn', '管', 'pipeline', '管线']
        self.manhole_layers = ['0污水井编号', 'manhole', '井编号']
        self.pipeline_layers = ['0非开挖-污水', 'pipeline', '管线']
        
        logger.info(f"🎯 独立DXF预处理器初始化完成 (网格大小: {grid_size})")
    # 在 dxf_processor.py 的 IndependentDXFProcessor 类中添加以下方法
    def extract_pipeline_info(self, label_content: str) -> Tuple[Optional[int], Optional[float], Optional[str]]:
        """
        从标注内容中提取管线信息
        :param label_content: 标注文本内容
        :return: 管径、长度、施工方法的元组
        """
        diameter = None
        length = None
        method = None
        
        # 提取管径（使用预编译的diameter_pattern）
        diam_match = self.diameter_pattern.search(label_content)
        if diam_match:
            try:
                diameter = int(diam_match.group(1))
            except ValueError:
                logger.warning(f"无法转换管径数值: {diam_match.group(1)}")
        
        # 提取长度（使用预编译的length_pattern）
        len_match = self.length_pattern.search(label_content)
        if len_match:
            try:
                length = float(len_match.group(1))
            except ValueError:
                logger.warning(f"无法转换长度数值: {len_match.group(1)}")
        
        # 提取施工方法（使用预编译的method_pattern）
        method_match = self.method_pattern.findall(label_content)
        if method_match:
            new_method_match = []
            for item in method_match:
                if item != "环":
                    new_method_match.append(item)

            method = "+".join(new_method_match)
        
        return diameter, length, method
    def preprocess_dxf(self, dxf_path: str) -> Optional[DXFAnalysisResult]:
        """
        预处理DXF文件 - 核心方法
        返回完整的分析结果，包含所有实体和空间索引
        """
        start_time = time.time()
        
        if not os.path.exists(dxf_path):
            logger.error(f"❌ DXF文件不存在: {dxf_path}")
            return None
        
        try:
            # 生成处理ID
            file_hash = self._calculate_file_hash(dxf_path)
            processing_id = f"dxf_{file_hash[:16]}_{int(time.time())}"
            
            logger.info(f"🔍 开始预处理DXF: {Path(dxf_path).name}")
            logger.info(f"📁 文件哈希: {file_hash}")
            logger.info(f"🆔 处理ID: {processing_id}")
            
            # 执行完整的DXF分析
            analysis_result = self._analyze_dxf_completely(dxf_path, processing_id, file_hash)
            analysis_result.processing_duration = time.time() - start_time
            
            logger.info(f"✅ DXF预处理完成: {Path(dxf_path).name}")
            logger.info(f"⏱️ 处理耗时: {analysis_result.processing_duration:.2f}秒")
            logger.info(f"📊 实体统计: 总{analysis_result.total_entities}个, "
                       f"井号{analysis_result.manholes_found}个, "
                       f"管线{analysis_result.pipelines_found}个")
            logger.info(f"📐 图纸范围: X({analysis_result.bounds['min_x']:.1f}-"# type: ignore# type: ignore
                       f"{analysis_result.bounds['max_x']:.1f}), "# type: ignore
                       f"Y({analysis_result.bounds['min_y']:.1f}-{analysis_result.bounds['max_y']:.1f})")# type: ignore
            logger.info(f"🏗️ 空间索引: {len(analysis_result.spatial_index.grid_data)}个网格")# type: ignore
            return analysis_result
            
        except Exception as e:
            logger.error(f"❌ DXF预处理失败 {dxf_path}: {e}")
            return None
    
    def _analyze_dxf_completely(self, dxf_path: str, processing_id: str, file_hash: str) -> DXFAnalysisResult:
        """完整分析DXF文件"""
        # 创建分析结果容器
        analysis_result = DXFAnalysisResult(
            processing_id=processing_id,
            dxf_path=dxf_path,
            file_hash=file_hash,
            analysis_time=datetime.now(),
            processing_duration=0.0,
            bounds={'min_x': float('inf'), 'min_y': float('inf'), 
                   'max_x': float('-inf'), 'max_y': float('-inf')}
        )
        
        # 读取DXF文档
        doc = ezdxf.readfile(dxf_path) # type: ignore
        msp = doc.modelspace()
        
        # 提取目标
        all_entities = []
        entity_count = 0
        
        logger.info("🔍 提取DXF实体...")
        
        for entity in msp:
            entity_info = self._extract_entity_info(entity)
            if entity_info:
                all_entities.append(entity_info)
                entity_count += 1
                
                # 更新边界
                for coord in ['x', 'y']:
                    min_key = f'min_{coord}'
                    max_key = f'max_{coord}'
                    value = getattr(entity_info, f'position_{coord}')
                    analysis_result.bounds[min_key] = min(analysis_result.bounds[min_key], value)  # type: ignore
                    analysis_result.bounds[max_key] = max(analysis_result.bounds[max_key], value) # type: ignore
        
        analysis_result.total_entities = entity_count
        analysis_result.all_entities = all_entities
        
        # 分类实体
        self._classify_entities(analysis_result)
        
        # 构建空间索引
        self._build_spatial_index(analysis_result)
        
        return analysis_result
    
    def _extract_entity_info(self, entity) -> Optional[DXFEntity]:
        """提取单个实体信息"""
        try:
            if entity.dxftype() not in ['TEXT', 'MTEXT']:
                return None
            
            # 获取文本内容
            if entity.dxftype() == 'TEXT':
                content = entity.dxf.text
            else:  # MTEXT
                content = entity.text # type: ignore
            
            content = str(content).strip()
            
            # 过滤空内容
            if not content or len(content) < 1:
                return None
            
            # 获取位置和图层
            position_x = float(entity.dxf.insert.x)
            position_y = float(entity.dxf.insert.y)
            layer = str(entity.dxf.layer)
            
            # 创建实体对象
            dxf_entity = DXFEntity(
                content=content,
                layer=layer,
                entity_type=entity.dxftype(),
                position_x=position_x,
                position_y=position_y
            )
            
            # 提取业务信息
            self._extract_business_info(dxf_entity)
            
            return dxf_entity
            
        except Exception as e:
            logger.debug(f"⚠️ 实体提取失败: {e}")
            return None
    
    def _classify_entities(self, analysis_result: DXFAnalysisResult):
        """分类实体"""
        manholes = 0
        pipelines = 0
        others = 0
        
        for entity in analysis_result.all_entities:# type: ignore
            # 基于图层分类
            if self._is_manhole_layer(entity.layer):
                entity.entity_type = "MANHOLE" # type: ignore
                manholes += 1
            elif self._is_pipeline_layer(entity.layer):
                entity.entity_type = "PIPELINE" # type: ignore
                pipelines += 1
            
        
        analysis_result.manholes_found = manholes
        analysis_result.pipelines_found = pipelines
        analysis_result.other_entities = others
        
        logger.info(f"📊 实体分类完成: 井号{manholes}个, 管线{pipelines}个, 其他{others}个")
    
    def _build_spatial_index(self, analysis_result: DXFAnalysisResult):
        """构建空间索引"""
        analysis_result.spatial_index = SpatialIndex(grid_size=self.grid_size)
        
        for idx, entity in enumerate(analysis_result.all_entities):# type: ignore
            analysis_result.spatial_index.add_entity(
                entity.position_x, 
                entity.position_y, 
                idx,
                analysis_result.bounds['min_x'],# type: ignore
                analysis_result.bounds['min_y']# type: ignore
            )
        
        logger.info(f"🏗️ 空间索引构建完成: {len(analysis_result.spatial_index.grid_data)}个网格")
    
    def _extract_business_info(self, entity: DXFEntity):
        """从实体内容提取业务信息"""
        # 提取管径
        diameter_match = self.diameter_pattern.search(entity.content)
        if diameter_match:
            try:
                entity.extracted_diameter = int(diameter_match.group(1))
            except ValueError:
                pass
        
        # 提取长度
        length_match = self.length_pattern.search(entity.content)
        if length_match:
            try:
                entity.extracted_length = float(length_match.group(1))
            except ValueError:
                pass
        
        # 提取方法
        method_matches = self.method_pattern.findall(entity.content)
        if method_matches:
            entity.extracted_method = '+'.join(method_matches[:3])
    
    def _is_manhole_layer(self, layer: str) -> bool:
        """判断是否为井号图层"""
        layer_lower = layer.lower()
        return any(keyword in layer_lower for keyword in self.manhole_layers)
    
    def _is_pipeline_layer(self, layer: str) -> bool:
        """判断是否为管线图层"""
        layer_lower = layer.lower()
        return any(keyword in layer_lower for keyword in self.pipeline_layers)
    
    def _is_manhole_content(self, content: str) -> bool:
        """判断是否为井号内容"""
        content_lower = content.lower()
        return any(keyword in content_lower for keyword in self.manhole_keywords)
    
    def _is_pipeline_content(self, content: str) -> bool:
        """判断是否为管线内容"""
        content_lower = content.lower()
        return any(keyword in content_lower for keyword in self.pipeline_keywords)
    
    def _calculate_file_hash(self, file_path: str) -> str:
        """计算文件哈希"""
        hasher = hashlib.md5()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    
    def find_manholes_by_prefix(self, analysis_result: DXFAnalysisResult, prefix: str) -> List[DXFEntity]:
        """根据前缀查找井号"""
        prefix_lower = prefix.lower()
        return [entity for entity in analysis_result.all_entities # type: ignore
                if entity.entity_type == "MANHOLE" and entity.content.lower().startswith(prefix_lower)]
    
    def find_nearby_pipelines(self, analysis_result: DXFAnalysisResult, 
                           x: float, y: float, search_radius: float = 50.0) -> List[DXFEntity]:
        """查找附近的管线标注"""
        if not analysis_result.all_entities:
            return []
        
        # 获取附近实体的索引
        nearby_indices = analysis_result.spatial_index.get_nearby_entities(# type: ignore
            x, y, 
            analysis_result.bounds['min_x'], # type: ignore
            analysis_result.bounds['min_y'], # type: ignore
            search_radius
        )
        
        # 过滤管线实体并计算精确距离
        results = []
        for idx in nearby_indices:
            entity = analysis_result.all_entities[idx]
            if entity.entity_type == "PIPELINE":
                distance = ((entity.position_x - x)**2 + (entity.position_y - y)**2)**0.5
                if distance <= search_radius:
                    results.append((entity, distance))
        
        # 按距离排序
        results.sort(key=lambda x: x[1])
        return [entity for entity, _ in results]
    
    def get_manhole_position(self, analysis_result: DXFAnalysisResult, manhole_id: str) -> Optional[Tuple[float, float]]:
        """获取指定井号的位置"""
        for entity in analysis_result.all_entities:# type: ignore
            if entity.entity_type == "MANHOLE" and entity.content == manhole_id:
                return (entity.position_x, entity.position_y)
        return None
    
    def save_analysis_result(self, analysis_result: DXFAnalysisResult, save_path: str):
        """保存分析结果到文件"""
        try:
            with open(save_path, 'w', encoding='utf-8') as f:
                json.dump(analysis_result.to_dict(), f, ensure_ascii=False, indent=2)
            logger.info(f"💾 分析结果保存到: {save_path}")
        except Exception as e:
            logger.error(f"❌ 保存分析结果失败: {e}")
    
    def load_analysis_result(self, load_path: str) -> Optional[DXFAnalysisResult]:
        """从文件加载分析结果"""
        try:
            with open(load_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return DXFAnalysisResult.from_dict(data)
        except Exception as e:
            logger.error(f"❌ 加载分析结果失败: {e}")
            return None