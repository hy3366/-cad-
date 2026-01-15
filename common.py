from datetime import datetime
import pandas as pd
import re
def clean_excel_date(x):
    """
    自定义函数：处理Excel混合格式日期
    - 统一返回字符串格式（'YYYY-MM-DD'）
    """
    pattern = r'(\d{1,2})[月/\-](\d{1,2})[日]?'
    
    if pd.isna(x):
        return ""  # 用空字符串代替NaN，避免后续比较问题
    
    # 处理Excel数字日期（45678这类数值）
    if isinstance(x, (int, float)):
        try:
            base_date = datetime(1899, 12, 30)
            date_obj = pd.Timedelta(days=x) + base_date
            return date_obj.strftime("%Y-%m-%d")  # 转为字符串
        except:
            return ""
    
    # 处理文本格式日期
    if isinstance(x, str):
        x = x.strip()
        if not x:
            return ""
        match = re.search(pattern, x)
        if not match:
            # 尝试直接解析完整日期格式（如2025-01-01）
            for fmt in ['%Y-%m-%d', '%Y/%m/%d', '%m-%d-%Y', '%m/%d/%Y']:
                try:
                    return datetime.strptime(x, fmt).strftime("%Y-%m-%d")
                except ValueError:
                    continue
            return ""
        
        # 处理月日格式（补全年份）
        year = datetime.now().year
        month = int(match.group(1))
        day = int(match.group(2))
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    
    return ""