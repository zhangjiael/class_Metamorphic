from classeval_perturbator.metrics import unbiased_pass_at_k


def test_pass_at_k_all_fail():
    assert unbiased_pass_at_k(5, 0, 1) == 0.0


def test_pass_at_k_any_success_at_five():
    assert unbiased_pass_at_k(5, 1, 5) == 1.0


def test_pass_at_one():
    assert unbiased_pass_at_k(5, 2, 1) == 0.4

