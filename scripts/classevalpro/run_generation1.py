"""调用模型生成代码；默认最多 3 题 × 2 条件 × 1 样本 = 6 次请求。"""

from settings import config, ensure_writable

from classeval_perturbator.config import artifact_dir
from classeval_perturbator.pro import dataset_rows, generate, select, tasks

MODE = "full"  # demo：3 条；full：全部 300 条
TASK_LIMIT = None  # None 按 MODE；或填正整数
RUN_ID = None  # 与扰动脚本保持一致
CONDITIONS = [
    "recode_func_rename_synonym_substitution"
]  # 可单独选择已有条件
REQUIRE_ALL_TASKS_VALID = False
OVERWRITE = True


def main():
    cfg = config(MODE, TASK_LIMIT, RUN_ID)
    run = artifact_dir(cfg)
    names = select(cfg, ",".join(CONDITIONS), original=True)
    if not names:
        raise ValueError("请在 settings.py 中选择生成条件")
    for name in names:
        rows = dataset_rows(cfg, name)
        invalid = [r["task_id"] for r in rows if not r["valid"] or not r.get("applicable", True)]
        if invalid and REQUIRE_ALL_TASKS_VALID:
            raise RuntimeError(f"{name} 存在无效或不可用任务：{', '.join(invalid)}")
        if [r["task_id"] for r in rows] != [r["task_id"] for r in tasks(cfg)]:
            raise RuntimeError(f"{name} 的任务数与当前设置不一致，请使用新 RUN_ID 重新准备")
    ensure_writable([run / "generations" / f"{name}.json" for name in names], OVERWRITE)
    calls = len(rows) * len(names) * int(cfg["generation"].get("n_samples", 1))
    print(f"条件：{', '.join(names)}；最多 API 请求：{calls}；输出：{run / 'generations'}")
    generate(cfg, ",".join(names))


if __name__ == "__main__":
    main()
