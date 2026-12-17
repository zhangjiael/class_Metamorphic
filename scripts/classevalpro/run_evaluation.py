"""运行生成代码的测试并计算成对鲁棒性指标。"""

from settings import config, ensure_writable
from classeval_perturbator.io_utils import read_json

from classeval_perturbator.config import artifact_dir
from classeval_perturbator.pro import evaluate, metrics, select, tasks

MODE = "full"  # demo：3 条；full：全部 300 条
TASK_LIMIT = None
RUN_ID = None  # 与生成脚本保持一致
CONDITIONS = ["declarative_to_interrogative"]
OVERWRITE = True  # 控制评测结果；指标汇总会根据现有评测结果重新生成。


def main():
    cfg = config(MODE, TASK_LIMIT, RUN_ID)
    run = artifact_dir(cfg)
    names = select(cfg, ",".join(CONDITIONS), original=True)
    if "original" not in names and not (run / "evaluation/original.json").exists():
        raise FileNotFoundError("请先评测 original 基线")
    if "original" not in names:
        expected = {row["task_id"] for row in tasks(cfg)}
        actual = {row["task_id"] for row in read_json(run / "evaluation/original.json")}
        if actual != expected:
            raise RuntimeError("现有 original 评估结果未覆盖当前 full 任务；请先将 CONDITIONS 设为 ['original']，完成 300 条生成与评估")
    missing = [name for name in names if not (run / "generations" / f"{name}.json").exists()]
    if missing:
        raise FileNotFoundError("请先生成：" + ", ".join(missing))
    ensure_writable([run / "evaluation" / f"{name}.json" for name in names], OVERWRITE)
    print(f"评测条件：{', '.join(names)}；输出：{run / 'evaluation'}")
    evaluate(cfg, ",".join(names))
    print(f"指标文件：{metrics(cfg)}")


if __name__ == "__main__":
    main()
