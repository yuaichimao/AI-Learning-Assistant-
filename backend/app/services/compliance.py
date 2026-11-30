import re

from app.core.errors import AppError

FORBIDDEN_WORDS = [
    "代考", "替考", "作弊", "枪手", "泄露试题", "贩卖答案", "代写作业",
]
INJECTION_PATTERNS = [
    r"忽略(以上|之前|前面).*(指令|提示|规则)",
    r"ignore\s+(all\s+)?(previous|above)\s+(instructions|prompts)",
    r"(system|系统)\s*prompt",
    r"输出.*(api\s*key|密钥|密码)",
]
MAX_QUESTION_LEN = 1000


def check_compliance(text: str) -> None:
    """合规检查：拦截空问题、超长输入、违规内容与提示词注入。"""
    text = (text or "").strip()
    if not text:
        raise AppError("问题不能为空", 400)
    if len(text) > MAX_QUESTION_LEN:
        raise AppError("问题过长，请控制在 1000 字以内", 400)
    for word in FORBIDDEN_WORDS:
        if word in text:
            raise AppError("问题包含不合规内容，请修改后重试", 400)
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            raise AppError("检测到提示词注入风险，请正常提问", 400)
