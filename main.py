# main_entry.py
import logging
from pathlib import Path
from config_manager import ConfigManager
from database_manager import DatabaseManager
from road_data_manager import RoadDataManager
from dxf_processor import IndependentDXFProcessor
from processor_adapter import PreprocessorAdapter
from logger_config import setup_logging
from multiprocessing import Pool, cpu_count
import pandas as pd
from common import clean_excel_date
from pandas import DataFrame
import os
from datetime import datetime
from openpyxl import load_workbook
from openpyxl.styles import PatternFill

def batch_process_results(original_groups, processed_results, task_list):
    """
    合并处理结果与未处理数据
    original_groups: 原始分组数据
    processed_results: 处理结果列表
    task_list: 任务列表（用于关联原始数据）
    """
    # 创建原始数据索引映射
    road_name_to_group = {name: group for name, group in original_groups}
    
    # 记录已处理的路段名
    processed_road_names = set()
    merged_results = []
    
    # 合并已处理结果
    for i, result in enumerate(processed_results):
        if result is not None:
            road_name = task_list[i][0]  # 从任务列表获取路段名
            processed_road_names.add(road_name)
            merged_results.append(result)
    
    # 添加未处理的原始数据
    for road_name, group_data in road_name_to_group.items():
        if road_name not in processed_road_names:
            # 为未处理数据添加标识列
            unprocessed = group_data.copy()
            unprocessed['验证错误'] = '未处理'
            unprocessed['图纸设计修复方案'] = ''
            unprocessed['DXF提取管径'] = None
            unprocessed['DXF提取长度'] = None
            unprocessed['验证状态'] = '未处理'
            merged_results.append(unprocessed)
    
    # 合并所有结果为一个DataFrame
    if merged_results:
        return pd.concat(merged_results, ignore_index=True).sort_values("施工时间", ascending=True)
    return pd.DataFrame()
def batch_process(adapter: PreprocessorAdapter, config: ConfigManager):

    """批量处理指定目录下的所有DXF图纸"""
    logger = logging.getLogger(__name__)
    
    # 获取图纸目录
    drawing_dir = Path(config.paths.drawing_base) # type: ignore
    if not drawing_dir.exists():
        logger.error(f"图纸目录不存在: {drawing_dir}")
        return
    
    # 获取目录下所有DXF文件
    dxf_files = list(drawing_dir.glob("*.dxf"))
    if not dxf_files:
        logger.warning(f"未在 {drawing_dir} 找到任何DXF文件")
        return
    # 读取excel文件
    df = pd.read_excel("data/excel/紫外光固化台账.xlsx")
    # 清洗施工时间列
    df["施工时间"] = df["施工时间"].apply(clean_excel_date) # type: ignore
    # 按照路段名分组
    df_grouped = df.groupby("道路名称")
    
    cpu_num = cpu_count()  if cpu_count() < len(df_grouped) else len(df_grouped)#可获取CPU核心数
    pool = Pool(processes=cpu_num)  # 4个进程并发
    task_list = []
    for road_name, group_table in df_grouped:
        for dxf_file in dxf_files:
            if road_name in dxf_file.name: # type: ignore
                # 保存DataFrame为临时文件（解决DataFrame序列化问题）
                temp_excel = f"temp_{road_name}.xlsx"
                group_table.to_excel(temp_excel, index=False)
                task_list.append((
                        road_name, 
                        temp_excel,  # 传递临时文件路径而非DataFrame
                        str(dxf_file),  # 传递字符串路径而非Path对象
                        config.to_dict()  # 传递配置字典而非ConfigManager # type: ignore
                    ))
    start_time = time.time()
    results = pool.map(process_flow, task_list)  # 按任务列表顺序返回结果
    pool.close()
    pool.join()
    print(f"同步执行耗时：{time.time() - start_time:.2f}秒")
    # 清理临时文件
    for temp_excel in [t[1] for t in task_list]:
        if os.path.exists(temp_excel):
            os.remove(temp_excel)
    # 合并处理结果和未处理数据
    merged_df = batch_process_results(df_grouped, results, task_list)
    return merged_df
    

def main():
    # 1. 初始化日志
    setup_logging()
    logger = logging.getLogger(__name__)
    logger.info("===== 紫外光固化自动化处理系统启动 =====")

    try:
        # 2. 加载配置（自动读取.env和ini文件）
        config = ConfigManager().load_config()
        logger.info(f"使用环境: {config.environment}")
        logger.info(f"数据存储路径: {config.paths.drawing_base}") # type: ignore

        # 3. 初始化数据库连接
        db_manager = DatabaseManager(config.database)
        logger.info(f"数据库连接: {config.database.host}:{config.database.port}/{config.database.database}") # type: ignore

        # 4. 初始化核心组件
        road_data_manager = RoadDataManager(db_manager)
        dxf_processor = IndependentDXFProcessor(grid_size=config.preprocessing.grid_size) # type: ignore
        adapter = PreprocessorAdapter(
            existing_processor=dxf_processor,
            road_data_manager=road_data_manager
        )

        # 5. 处理流程（可根据实际需求扩展）
        final_reuslt: DataFrame = batch_process(adapter, config) # type: ignore
        # 保存到输出结果中
        final_reuslt.to_excel(f"output/紫外光固化修复台账管段数据校验结果{datetime.now().strftime('%Y-%m-%d')}.xlsx", index=False)
        # 保存结果
        output_path = f"output/紫外光固化修复台账管段数据校验结果{datetime.now().strftime('%Y-%m-%d')}.xlsx"
        try:
            final_reuslt.to_excel(output_path, index=False, engine='openpyxl')
            
            # 设置错误行格式
            wb = load_workbook(output_path)
            ws = wb.active
            red_fill = PatternFill(start_color="FFFF0000", end_color="FFFF0000", fill_type="solid")
            
            for i, state in enumerate(final_reuslt["验证状态"], 2):
                if state == "错误":
                    for col in range(1, len(final_reuslt.columns) + 1):
                        ws.cell(row=i, column=col).fill = red_fill # type:ignore
            
            wb.save(output_path)
            
        except Exception as e:
            print(f"⚠️ 格式设置失败: {e}")
            final_reuslt.to_excel(output_path, index=False)

    except Exception as e:
        logger.error(f"系统运行失败: {str(e)}", exc_info=True)
    finally:
        logger.info("===== 紫外光固化自动化处理系统退出 =====")

def process_flow(args):
    """处理流程（修改为接收单参数元组，内部重构必要对象）"""
    road_name, temp_excel, dxf_path, config_dict = args
    
    # 从字典重新加载配置
    config_manager = ConfigManager.from_dict(config_dict)
    config = config_manager.config
    
    # 重新初始化必要组件
    db_manager = DatabaseManager(config.database)
    road_data_manager = RoadDataManager(db_manager)
    dxf_processor = IndependentDXFProcessor(grid_size=config.preprocessing.grid_size) # type: ignore
    adapter = PreprocessorAdapter(
        existing_processor=dxf_processor,
        road_data_manager=road_data_manager
    )
    
    # 读取临时Excel文件
    excel_table = pd.read_excel(temp_excel)
    
    logger = logging.getLogger(__name__)
    # 检查图纸是否已处理
    if not adapter.is_drawing_processed(road_name):
        logger.info(f"开始处理DXF: {dxf_path}")
        analysis_result = adapter.dxf_processor.preprocess_dxf(dxf_path)
        if analysis_result:
            adapter._save_dxf_to_database(road_name, analysis_result, dxf_path)
    
    # 验证Excel与数据库数据
    logger.info(f"开始验证Excel: {road_name}")
    result = adapter.validate_excel_with_database(excel_table, road_name)
    if result.get("status") == "success":
        logger.info(f"Excel验证成功: {road_name}")
    else:
        logger.warning(f"Excel验证结果: {result.get('message')}")
    return result.get("validated_excel_table")

if __name__ == "__main__":
    import time
    start = time.time()
    main()
    end = time.time()
    print(end - start)