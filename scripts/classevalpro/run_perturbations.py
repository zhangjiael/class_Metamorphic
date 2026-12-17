"""准备原始数据并生成扰动数据；不调用代码生成模型。"""

from settings import config, ensure_writable

from classeval_perturbator.config import artifact_dir
from classeval_perturbator.dataset import normalize_task
from classeval_perturbator.io_utils import read_json, read_jsonl
from classeval_perturbator.pro import perturb, prepare, select, tasks

# demo：优先选 124、0、5 号任务；full：全部 300 条。其他数量可用 TASK_LIMIT 指定。
MODE = "full"
TASK_LIMIT = None
RUN_ID = None  # None 自动按 MODE 隔离输出；也可自定义 pro_ 开头的名称。

# None 表示所有配置的自然语言和方法名条件（部分条件可能调用付费 API）。
PERTURBATORS = [
    "declarative_to_interrogative"
]
# 可选 ["class"]、["method"]、["class", "method"]。
SCOPES = ["class", "method"]
RAW_CLASSEVAL_REPHRASING = False  # True：只试验上游原版改写，不做 Pro 保护
OVERWRITE = True


def main():
    cfg = config(MODE, TASK_LIMIT, RUN_ID)
    cfg["perturbation"]["scopes"] = SCOPES
    cfg["perturbation"]["raw_classeval_rephrasing"] = RAW_CLASSEVAL_REPHRASING
    run = artifact_dir(cfg)
    names = select(cfg, "all" if PERTURBATORS is None else ",".join(PERTURBATORS))
    if not names:
        raise ValueError("请在 settings.py 中至少选择一个扰动条件")
    ensure_writable([run / "datasets/perturbed" / f"{name}.jsonl" for name in names], OVERWRITE)
    baseline = run / "datasets/original.jsonl"
    manifest = run / "manifest.json"
    audit = run / "description.json"
    if any(path.exists() for path in (baseline, manifest, audit)):
        if not all(path.exists() for path in (baseline, manifest, audit)):
            raise RuntimeError("已有数据不完整，请使用新的 RUN_ID")
        expected = [normalize_task(task) for task in tasks(cfg)]
        existing = read_jsonl(baseline)
        if existing[:len(expected)] != expected:
            raise RuntimeError("已有基线与当前任务不一致，请使用新的 RUN_ID")
        previous = read_json(manifest)
        if previous.get("config", {}).get("perturbation", {}).get("scopes") != SCOPES:
            raise RuntimeError("已有实验的扰动范围与当前设置不同，请使用新的 RUN_ID")
        print(f"复用原始数据：{baseline}")
    else:
        print(f"准备数据：{prepare(cfg)}")
    print(f"任务数：{cfg['experiment']['task_limit']}；扰动条件：{', '.join(names)}")
    print("注意：rephrasing_sentence 和 declarative_to_interrogative 自身可能调用付费 API。")
    for path in perturb(cfg, ",".join(names)):
        print(f"扰动数据：{path}")


if __name__ == "__main__":
    main()
