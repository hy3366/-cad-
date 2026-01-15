#!/usr/bin/env python3
"""
Excel数据处理器 - 专门处理Excel表格中的管段信息
"""
import logging
import pandas as pd
from pandas import DataFrame
from typing import Optional
from ezdxf.math import Vec2
from concurrent.futures import ThreadPoolExecutor, as_completed
from openpyxl import load_workbook
from openpyxl.styles import PatternFill
logger = logging.getLogger(__name__)

class ExcelProcessor:
    def parallel_process_with_regex(self,dxf_processor, manhole_pairs, analysis_result,search_radius_factor=0.3):
        """使用正则表达式的并行处理"""
        def process_single_pair(pair):
            manhole_a, manhole_b = pair
            
            point_a = dxf_processor.get_manhole_position(analysis_result,manhole_a)
            point_b = dxf_processor.get_manhole_position(analysis_result,manhole_b)
            
            if point_a is None or point_b is None:
                return {
                    'manhole_a': manhole_a,
                    'manhole_b': manhole_b,
                    'status': 'error',
                    'error': '井号未找到',
                    'extracted_diameter': None,
                    'extracted_length': None,
                    'extracted_method': ''
                }
            # 关键修复：将元组转换为Vec2对象（若返回的是元组）
            if isinstance(point_a, tuple):
                point_a = Vec2(point_a[0], point_a[1])
            if isinstance(point_b, tuple):
                point_b = Vec2(point_b[0], point_b[1])
            # 计算中点
            midpoint = Vec2((point_a.x + point_b.x) / 2, (point_a.y + point_b.y) / 2)
            distance_ab = point_a.distance(point_b) # 这儿需要修改
            search_radius = max(distance_ab * search_radius_factor, 50.0) 
            
            # 查找附近标注
            nearby_labels = dxf_processor.find_nearby_pipelines(analysis_result, midpoint.x,midpoint.y, search_radius) # 这儿需要修改
            # 使用正则表达式提取信息
            extracted_diameter, extracted_length, extracted_method = None, None, ""
            
            if nearby_labels:
                closest_label = nearby_labels[0]
                extracted_diameter = closest_label.extracted_diameter
                extracted_length = closest_label.extracted_length
                extracted_method = closest_label.extracted_method
            
            return {
                'manhole_a': manhole_a,
                'manhole_b': manhole_b,
                'status': 'success',
                'extracted_diameter': extracted_diameter,
                'extracted_length': extracted_length,
                'extracted_method': extracted_method
            }
        
        # 使用线程池并行处理
        with ThreadPoolExecutor(max_workers=min(8, len(manhole_pairs))) as executor:
            futures = {executor.submit(process_single_pair, pair): pair for pair in manhole_pairs}
            results = []
            
            for future in as_completed(futures):
                try:
                    results.append(future.result())
                except Exception as e:
                    pair = futures[future]
                    results.append({
                        'manhole_a': pair[0],
                        'manhole_b': pair[1],
                        'status': 'error',
                        'error': str(e),
                        'extracted_diameter': None,
                        'extracted_length': None,
                        'extracted_method': ''
                    })
        
        result_dict = {(r['manhole_a'], r['manhole_b']): r for r in results}
        return [result_dict.get(pair, {
            'manhole_a': pair[0],
            'manhole_b': pair[1],
            'status': 'error',
            'error': '处理失败',
            'extracted_diameter': None,
            'extracted_length': None,
            'extracted_method': ''
        }) for pair in manhole_pairs]



    def validate_excel(self,dxf_processor,excel_table: DataFrame, analysis_result):
        split_manhole_results = excel_table["管段编号"].astype(str).str.split("-", n=1, expand=True)
        excel_table["起始井号"] = split_manhole_results[0].str.strip()
        excel_table['终止井号'] = split_manhole_results[1].str.strip() if split_manhole_results.shape[1] > 1 else ""
        results = []
        # 4. 准备管段对并行处理
        manhole_pairs = list(zip(excel_table['起始井号'], excel_table['终止井号']))
        batch_results = self.parallel_process_with_regex(dxf_processor, manhole_pairs, analysis_result)
        for i, (_, row) in enumerate(excel_table.iterrows()):
            result = batch_results[i] if i < len(batch_results) else {'status': 'error'}
            excel_diameter = row['管径'] if pd.notna(row['管径']) else None
            excel_length = row['管段长度'] if pd.notna(row['管段长度']) else None
            last_data = ""  # 默认空值，确保任何分支都能访问
            errors = []
            has_error = False
            
            if result.get('status') == 'success':
                dxf_diameter = result.get('extracted_diameter')
                dxf_length = result.get('extracted_length')
                last_data = result.get('extracted_method', '')
                
                # 使用正则表达式进行精确比对
                if excel_diameter is not None and dxf_diameter is not None:
                    if excel_diameter != dxf_diameter:
                        errors.append(f"管径不匹配: Excel={excel_diameter}, DXF={dxf_diameter}")
                        has_error = True
                elif excel_diameter is not None:
                    errors.append("DXF中未找到管径信息")
                    has_error = True
                    
                if excel_length is not None and dxf_length is not None:
                    # 使用正则表达式验证数值格式和精度
                    if abs(excel_length - dxf_length) > 0.01:
                        errors.append(f"长度不匹配: Excel={excel_length:.2f}, DXF={dxf_length:.2f}")
                        has_error = True
                elif excel_length is not None:
                    errors.append("DXF中未找到长度信息")
                    has_error = True
            else:
                errors.append(result.get('error', '处理失败'))
                has_error = True
            
            results.append({
                'errors': errors,
                'has_error': has_error,
                'last_data': last_data, # type: ignore
                'dxf_diameter': result.get('extracted_diameter'),
                'dxf_length': result.get('extracted_length')
            })
        # 添加结果列
        excel_table['验证错误'] = [', '.join(r['errors']) for r in results]
        excel_table['图纸设计修复方案'] = [r['last_data'] for r in results]
        excel_table['DXF提取管径'] = [r['dxf_diameter'] for r in results]
        excel_table['DXF提取长度'] = [r['dxf_length'] for r in results]
        excel_table['验证状态'] = ['错误' if r['has_error'] else '正确' for r in results]
        return excel_table