from pathlib import Path
import sys


# ============================================================
# 1. 项目路径
# ============================================================

PROJECT_ROOT = Path(
    r"F:\data\code\lab\ClassEval-Perturbator"
).resolve()

SRC_DIR = PROJECT_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


# ============================================================
# 2. 实验配置
# ============================================================

# demo：只处理前3条ClassEval任务
# full：处理全部100条ClassEval任务
MODE = "full"


# None表示执行全部21个扰动条件。
#
# 如果只执行部分扰动，可以修改为：
#
# PERTURBATORS = [
#     "keyboard_typo",
#     "synonym_substitution",
# ]
#
PERTURBATORS = [
    "rephrasing_sentence",
]


# ============================================================
# 3. 导入项目代码
# ============================================================

from classeval_perturbator.config import (
    artifact_dir,
    load_config,
    load_perturbator_config,
)
from classeval_perturbator.dataset import prepare_dataset
from classeval_perturbator.perturb import perturb_all


def main():
    # 根据MODE选择配置文件
    config_path = PROJECT_ROOT / "configs" / f"{MODE}.yaml"

    if not config_path.exists():
        raise FileNotFoundError(
            f"配置文件不存在：{config_path}"
        )

    print("=" * 70)
    print("ClassEval-Perturbator")
    print("=" * 70)
    print(f"运行模式：{MODE}")
    print(f"配置文件：{config_path}")

    # 加载配置
    config = load_config(config_path)

    # 读取全部可用扰动器
    perturbator_config = load_perturbator_config(config)
    available_names = list(perturbator_config.keys())

    if PERTURBATORS is None:
        selected_names = available_names
    else:
        selected_names = PERTURBATORS

    # 检查扰动器名称
    unknown_names = sorted(
        set(selected_names) - set(available_names)
    )

    if unknown_names:
        raise ValueError(
            "存在未知的扰动器："
            + ", ".join(unknown_names)
        )

    print(f"基础随机种子：{config['experiment']['seed']}")
    print(
        "任务数量："
        + (
            "全部任务"
            if config["experiment"].get("task_limit") is None
            else str(config["experiment"]["task_limit"])
        )
    )
    print(f"扰动条件数量：{len(selected_names)}")

    for index, name in enumerate(selected_names, start=1):
        print(f"  {index:02d}. {name}")

    print("=" * 70)

    # ========================================================
    # 4. 准备原始ClassEval数据
    # ========================================================

    print("\n[1/2] 正在标准化ClassEval数据……")

    original_output = prepare_dataset(config)
    description_output = artifact_dir(config) / "description.json"

    print(f"原始标准化数据已保存：\n{original_output}")
    print(f"实际扰动描述已保存：\n{description_output}")

    # ========================================================
    # 5. 执行NLPerturbator
    # ========================================================

    print("\n[2/2] 正在执行NLPerturbator变换……")

    generated_files = perturb_all(
        config=config,
        selected=selected_names,
    )

    # ========================================================
    # 6. 输出结果
    # ========================================================

    run_directory = artifact_dir(config)
    perturbed_directory = (
        run_directory
        / "datasets"
        / "perturbed"
    )

    print("\n" + "=" * 70)
    print("变换完成")
    print("=" * 70)

    print(f"\n原始标准化数据：\n{original_output}")
    print(f"\n实际扰动描述：\n{description_output}")

    print(
        f"\n扰动数据目录：\n"
        f"{perturbed_directory}"
    )

    print(
        f"\n共生成 {len(generated_files)} "
        f"个扰动数据集文件："
    )

    for path in generated_files:
        print(f"  {path.name}")

    print("\n注意：")
    print(
        "rephrasing_sentence 和 "
        "declarative_to_interrogative 会调用DeepSeek-R1。"
    )


if __name__ == "__main__":
    main()
