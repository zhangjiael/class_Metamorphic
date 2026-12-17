"""ClassEval-Pro demo 配置；四个脚本共用这些设置。"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from classeval_perturbator.pro import load_pro_config

# 加粗修饰与方法引用、字段引用、嵌套行内引用。
DEMO_TASK_IDS = ["ClassEval_124", "ClassEval_0", "ClassEval_5"]


def config(mode="demo", task_limit=None, run_id=None):
    result = load_pro_config(PROJECT_ROOT / "configs/classeval_pro_full.yaml")
    if mode not in {"demo", "full"}:
        raise ValueError("MODE 只能为 demo 或 full")
    if task_limit is not None and (not isinstance(task_limit, int) or task_limit <= 0):
        raise ValueError("TASK_LIMIT 必须为正整数或 None")
    limit = task_limit if task_limit is not None else (3 if mode == "demo" else 300)
    run_id = run_id or ("pro_markdown_demo" if mode == "demo" else "pro_classeval_full")
    if not run_id.startswith("pro_"):
        raise ValueError("RUN_ID 必须以 pro_ 开头")
    result["experiment"].update(run_id=run_id, task_limit=limit)
    if mode == "demo":
        result["experiment"]["priority_task_ids"] = DEMO_TASK_IDS.copy()
    return result


def ensure_writable(paths, overwrite=False):
    existing = [path for path in paths if path.exists()]
    if existing and not overwrite:
        raise FileExistsError(
            "输出已存在，为避免覆盖请修改 RUN_ID 或将 OVERWRITE 设为 True：\n"
            + "\n".join(map(str, existing))
        )
