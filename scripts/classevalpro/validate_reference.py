"""运行数据集参考实现，检查当前环境能否执行对应测试。"""

from settings import config, ensure_writable

from classeval_perturbator.config import artifact_dir
from classeval_perturbator.pro import evaluate

MODE = "demo"  # demo：3 条；full：全部 300 条
TASK_LIMIT = None
RUN_ID = None
OVERWRITE = False


def main():
    cfg = config(MODE, TASK_LIMIT, RUN_ID)
    output = artifact_dir(cfg) / "evaluation/reference.json"
    ensure_writable([output], OVERWRITE)
    evaluate(cfg, "original", reference=True)
    print(f"参考测试结果：{output}")


if __name__ == "__main__":
    main()
