from __future__ import annotations

import importlib
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

NL_AUGMENTER_CLASSES = {
    "BackTranslation": "back_translation",
    "ButterFingersPerturbation": "butter_fingers_perturbation",
    "ChangeCharCase": "change_char_case",
    "EnglishInflectionalVariation": "english_inflectional_variation",
    "SwapCharactersPerturbation": "swap_characters",
    "SynonymInsertion": "synonym_insertion",
    "SynonymSubstitution": "synonym_substitution",
    "TenseTransformationPast": "tense",
    "TenseTransformationFuture": "tense",
    "WhitespacePerturbation": "whitespace_perturbation",
}

_NLTK_RESOURCE_PATHS = {
    "averaged_perceptron_tagger": "taggers/averaged_perceptron_tagger",
    "averaged_perceptron_tagger_eng": "taggers/averaged_perceptron_tagger_eng",
    "omw-1.4": "corpora/omw-1.4.zip",
    "sentiwordnet": "corpora/sentiwordnet",
    "stopwords": "corpora/stopwords",
    "universal_tagset": "taggers/universal_tagset",
    "wordnet": "corpora/wordnet",
    "wordnet_ic": "corpora/wordnet_ic",
}


def _avoid_rechecking_installed_nltk_data() -> None:
    """Skip upstream's unconditional downloads for locally installed data."""
    import nltk

    if getattr(nltk.download, "_classeval_installed_data_guard", False):
        return
    original_download = nltk.download

    def guarded_download(info_or_id: Any, *args: Any, **kwargs: Any) -> Any:
        names = info_or_id if isinstance(info_or_id, (list, tuple)) else [info_or_id]
        for name in names:
            resource = _NLTK_RESOURCE_PATHS.get(str(name))
            if resource is None:
                return original_download(info_or_id, *args, **kwargs)
            try:
                nltk.data.find(resource)
            except LookupError:
                return original_download(info_or_id, *args, **kwargs)
        return True

    guarded_download._classeval_installed_data_guard = True
    nltk.download = guarded_download


def _package_root(config: dict[str, Any]) -> Path:
    configured = config.get("paths", {}).get("nlaugmenter_root")
    if not configured or str(configured).startswith("${"):
        raise RuntimeError(
            "NLAUGMENTER_ROOT is not configured. Point it to the robustextended "
            "checkout containing nlaugmenter/."
        )
    root = Path(configured).resolve()
    candidates = [root, root / "robustextended"]
    for candidate in candidates:
        if (candidate / "nlaugmenter" / "__init__.py").is_file():
            return candidate
    raise FileNotFoundError(
        f"Could not find nlaugmenter/__init__.py under {root}. Set NLAUGMENTER_ROOT correctly."
    )


def load_nlaugmenter_operator(config: dict[str, Any], class_name: str) -> Callable[..., str]:
    """Create a text operator backed by robustextended's NL-Augmenter fork."""
    if class_name not in NL_AUGMENTER_CLASSES:
        raise ValueError(f"Unsupported NL-Augmenter class: {class_name}")

    _avoid_rechecking_installed_nltk_data()

    package_root = _package_root(config)
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))
    # robustextended's package __init__ eagerly imports every transformation,
    # which makes a lightweight operation such as whitespace perturbation
    # require the large back-translation stack. Register a normal namespace
    # package and import only the requested transformation module instead.
    package_dir = package_root / "nlaugmenter"
    package = sys.modules.get("nlaugmenter")
    if package is None:
        package = types.ModuleType("nlaugmenter")
        package.__path__ = [str(package_dir)]
        package.__package__ = "nlaugmenter"
        sys.modules["nlaugmenter"] = package
    # The transformations only read ``spacy_nlp`` from this module. The
    # upstream initializer imports torchtext solely for an unused shared GloVe
    # cache, which is unnecessary here and has strict PyTorch ABI coupling.
    initialize_module = "nlaugmenter.utils.initialize"
    if initialize_module not in sys.modules:
        initialize = types.ModuleType(initialize_module)
        initialize.spacy_nlp = None
        sys.modules[initialize_module] = initialize
    module_name = NL_AUGMENTER_CLASSES[class_name]
    module = importlib.import_module(f"nlaugmenter.transformations.{module_name}.transformation")
    operation_class = getattr(module, class_name)
    operation_cache: dict[tuple[tuple[str, str], ...], Any] = {}

    def operator(text: str, seed: int = 0, **parameters: Any) -> str:
        pro_translate_long = parameters.pop("_pro_translate_long", False)
        pro_max_length = parameters.pop("_pro_max_length", 1024)
        # Loading spaCy pipelines is expensive, and BackTranslation loads two
        # ~1 GB translation models. Reuse one operation for identical
        # constructor parameters instead of reloading it for every ClassEval
        # description and every identifier-safety retry.
        cache_key = tuple(sorted((key, repr(value)) for key, value in parameters.items()))
        operation = operation_cache.get(cache_key)
        if operation is None:
            operation = operation_class(seed=seed, **parameters)
            operation_cache[cache_key] = operation
        else:
            operation.seed = seed
            nested = getattr(operation, "insert_word_transformation", None)
            if nested is not None:
                nested.seed = seed
        # Use robustextended's transformation implementation directly for all
        # operations, including BackTranslation. This preserves its original
        # WMT19 decoding parameters (default en->de generation, two-beam de->en
        # generation, and the built-in 360-character cutoff).
        if pro_translate_long and class_name == "BackTranslation":
            if not isinstance(pro_max_length, int) or pro_max_length < 2:
                raise ValueError("back-translation max_length must be an integer >= 2")
            en_ids = operation.tokenizer_en_de.encode(text, return_tensors="pt")
            en_limit = operation.model_en_de.config.max_position_embeddings
            de_limit = operation.model_de_en.config.max_position_embeddings
            if pro_max_length > min(en_limit, de_limit):
                raise ValueError("back-translation max_length exceeds model position limit")
            if en_ids.shape[-1] > en_limit:
                raise ValueError(
                    f"English input exceeds model limit: {en_ids.shape[-1]} > {en_limit} tokens"
                )
            de_ids = operation.model_en_de.generate(en_ids, max_length=pro_max_length)
            german = operation.tokenizer_en_de.decode(de_ids[0], skip_special_tokens=True)
            de_input = operation.tokenizer_de_en.encode(german, return_tensors="pt")
            if de_input.shape[-1] > de_limit:
                raise ValueError(
                    f"German input exceeds model limit: {de_input.shape[-1]} > {de_limit} tokens"
                )
            result_ids = operation.model_de_en.generate(
                de_input,
                num_return_sequences=operation.max_outputs,
                num_beams=operation.num_beams,
                max_length=pro_max_length,
            )
            outputs = [operation.tokenizer_de_en.decode(result_ids[0], skip_special_tokens=True)]
        else:
            outputs = operation.generate(text)
        if not outputs or not isinstance(outputs[0], str):
            raise ValueError(f"{class_name}.generate() returned no text output")
        return outputs[0]

    operator.__name__ = f"nlaugmenter_{class_name}"
    return operator
